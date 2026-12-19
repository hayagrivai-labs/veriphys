"""Every way in which a well-formed contract can be wrong must have its own diagnostic."""

import pytest
from support import EXAMPLES, contract_of, edit, errors

from veriphys.contracts.parser import read_contract
from veriphys.contracts.semantics import require_valid, validate_contract
from veriphys.errors import ContractError

DECAY, OSCILLATOR, HEAT = "exponential-decay", "damped-oscillator", "heat-mms"
HARMONIC = "harmonic-oscillator"


def claim(document, name):
    return next(item for item in document["claims"] if item["id"] == name)


def parameter(document, name):
    return next(item for item in document["problem"]["parameters"] if item["name"] == name)


def oracle(document, name):
    return next(item for item in document["oracles"] if item["id"] == name)


@pytest.mark.parametrize("name", [DECAY, "harmonic-oscillator", OSCILLATOR, HEAT])
def test_packaged_contracts_are_valid(name):
    contract = contract_of(name)
    assert errors(contract) == set()
    codes = {item.code for item in validate_contract(contract)}
    assert "review.contract" in codes  # no expert review is claimed


def test_fixture_contract_is_valid():
    assert errors(read_contract(EXAMPLES / "contracts" / "logistic.yaml")) == set()


CASES = [
    # -- domains and parameters
    (DECAY, lambda d: parameter(d, "rate").update(nominal=9.0), "domain.nominal"),
    (DECAY, lambda d: parameter(d, "rate")["range"].update(min=4.0), "domain.empty"),
    (DECAY, lambda d: parameter(d, "rate")["range"].update(min=-1.0), "domain.constraint"),
    (OSCILLATOR, lambda d: parameter(d, "damping").update(
        nominal=-0.5, range={"min": -1.0, "max": 1.0}), "domain.constraint"),
    (DECAY, lambda d: d["problem"]["grid"].update(stop=0.0), "domain.empty"),
    (DECAY, lambda d: d["verification"]["sampling"]["explicit_cases"][0]["parameters"].update(
        rate=50.0), "domain.case"),
    (DECAY, lambda d: d["verification"]["sampling"]["explicit_cases"][0]["parameters"].update(
        spin=1.0), "link.input"),
    (DECAY, lambda d: d["problem"]["grid"].update(start=1e17, stop=1e17 + 100),
     "domain.resolution"),
    (HEAT, lambda d: d["problem"]["grid"].update(stop=2.0), "domain.resolution"),
    (HEAT, lambda d: claim(d, "heat.order")["predicate"].update(levels=[11, 21, 41, 81, 161, 321]),
     "domain.resolution"),
    # -- symbols and links
    (DECAY, lambda d: parameter(d, "rate").update(symbol="y"), "link.duplicate"),
    (DECAY, lambda d: parameter(d, "rate").update(symbol="pi"), "symbol.reserved"),
    (DECAY, lambda d: d["claims"].append(dict(claim(d, "decay.bound"))), "link.duplicate"),
    (DECAY, lambda d: claim(d, "decay.bound")["applicability"].update(
        assumptions=["missing"]), "link.assumption"),
    (DECAY, lambda d: claim(d, "decay.reference")["predicate"].update(oracle="missing"),
     "link.oracle"),
    (DECAY, lambda d: d.update(obligations=[
        {"id": "extra", "claim_id": "missing", "required": True}]), "link.claim"),
    (DECAY, lambda d: d.update(obligations=[
        {"id": "extra", "claim_id": "decay.bound", "required": True, "tolerance": "missing"}]),
     "link.tolerance"),
    # -- expressions and units
    (DECAY, lambda d: d["problem"]["derivatives"].update(y="-k*z"), "expression.invalid"),
    (DECAY, lambda d: d["problem"]["derivatives"].update(y="-k"), "unit.inconsistent"),
    (DECAY, lambda d: parameter(d, "rate").update(unit="kg"), "unit.inconsistent"),
    (DECAY, lambda d: parameter(d, "rate").update(unit="bananas"), "unit.invalid"),
    (OSCILLATOR, lambda d: claim(d, "oscillator.energy")["predicate"].update(unit="N"),
     "unit.inconsistent"),
    (DECAY, lambda d: oracle(d, "closed_form")["implementation"]["expressions"].update(
        y="y0*exp(-k)"), "unit.inconsistent"),
    (HARMONIC, lambda d: d["problem"]["variables"][1].update(unit="mm"), "unit.scale"),
    (DECAY, lambda d: parameter(d, "rate").update(unit="1/min"), "unit.scale"),
    # -- claims that would prove nothing
    (DECAY, lambda d: claim(d, "decay.linearity")["predicate"].update(constants={"a": 1.0}),
     "claim.vacuous"),
    (DECAY, lambda d: claim(d, "decay.linearity")["predicate"].update(initial_conditions={}),
     "claim.vacuous"),
    (DECAY, lambda d: claim(d, "decay.order")["predicate"].update(minimum=0.0), "claim.vacuous"),
    (DECAY, lambda d: claim(d, "decay.order")["predicate"].update(expected=9.0), "claim.order"),
    (DECAY, lambda d: claim(d, "decay.order")["predicate"].update(levels=[0.1, 0.2, 0.3]),
     "claim.levels"),
    (HEAT, lambda d: claim(d, "heat.order")["predicate"].update(levels=[11.5, 21, 41]),
     "claim.levels"),
    (DECAY, lambda d: [c.update(required=False) for c in d["claims"]], "claim.none_required"),
    (DECAY, lambda d: d.update(obligations=[
        {"id": "weak", "claim_id": "decay.bound", "required": False}]), "claim.weakened"),
    (DECAY, lambda d: d.update(obligations=[
        {"id": "tight", "claim_id": "decay.reference", "required": False},
        {"id": "loose", "claim_id": "decay.reference", "required": True}]), "claim.weakened"),
    (DECAY, lambda d: d.update(obligations=[
        {"id": "strong", "claim_id": "decay.order", "required": True}]), "claim.weakened"),
    (DECAY, lambda d: claim(d, "decay.monotone")["predicate"].update(quantity="k", unit="1/s"),
     "claim.vacuous"),
    (DECAY, lambda d: claim(d, "decay.linearity")["predicate"].update(
        initial_conditions={"y": "y0"}, expected={"y": "y"}), "claim.vacuous"),
    (DECAY, lambda d: d.update(claims=[claim(d, "decay.units")]), "claim.vacuous"),
    # -- tolerances
    (DECAY, lambda d: d["verification"]["tolerances"].pop("decay.reference"), "tolerance.missing"),
    (DECAY, lambda d: d["verification"]["tolerances"]["decay.reference"].update(
        absolute=0.0, relative=0.0), "tolerance.zero"),
    (DECAY, lambda d: d["verification"]["tolerances"]["decay.reference"].update(relative=1.0),
     "tolerance.vacuous"),
    # -- oracles
    (DECAY, lambda d: claim(d, "decay.numerical")["predicate"].update(oracle="closed_form"),
     "oracle.kind"),
    (DECAY, lambda d: claim(d, "decay.reference")["predicate"].update(oracle="dop853"),
     "oracle.kind"),
    (DECAY, lambda d: oracle(d, "dop853").update(kind="analytical"), "oracle.kind"),
    (OSCILLATOR, lambda d: parameter(d, "damping").update(
        constraint={"gte": -1.0}, range={"min": -0.1, "max": 8.0}), "oracle.domain"),
    (DECAY, lambda d: oracle(d, "dop853")["implementation"].update(name="my.oracle"),
     "oracle.unknown"),
    (DECAY, lambda d: oracle(d, "dop853")["implementation"].update(
        name="pde.diffusion_1d.crank_nicolson"), "oracle.domain"),
    (DECAY, lambda d: oracle(d, "closed_form")["provenance"].update(derived_from=["closed_form"]),
     "oracle.graph"),
    (DECAY, lambda d: d["oracle_relationships"][0].update(asserted="INDEPENDENT_EVIDENCE_ROUTE"),
     "oracle.false_relationship"),
    # -- candidate interface
    (DECAY, lambda d: d["candidate"].update(adapter="veriphys.adapter.pde1d.v1"),
     "candidate.adapter"),
    (DECAY, lambda d: d["candidate"].update(output_units={"y": "kg"}), "candidate.units"),
    (DECAY, lambda d: d["candidate"].update(output_units={}), "candidate.units"),
    (HEAT, lambda d: claim(d, "heat.bound").update(predicate={
        "kind": "invariant", "quantity": "u", "unit": "K", "relation": "constant"}),
     "claim.unsupported"),
]  # fmt: skip


@pytest.mark.parametrize(("name", "change", "expected"), CASES)
def test_semantic_error(name, change, expected):
    contract = edit(contract_of(name), change)
    assert expected in errors(contract)
    with pytest.raises(ContractError) as caught:
        require_valid(contract)
    assert expected in {item.code for item in caught.value.diagnostics}


def test_uninformative_nominal_values_are_pointed_out():
    contract = edit(contract_of(OSCILLATOR), lambda d: parameter(d, "mass").update(nominal=1.0))
    found = [item for item in validate_contract(contract) if item.severity == "info"]
    assert any(item.code == "domain.uninformative_nominal" for item in found)


@pytest.mark.parametrize(
    ("levels", "warned"),
    [([0.5, 0.25, 0.125], False), ([0.4, 0.2, 0.1], True), ([1.0, 0.5, 0.25], True)],
)
def test_steps_that_do_not_divide_the_output_interval_are_pointed_out(levels, warned):
    """The study of the decay contract has an output interval of 0.5."""
    contract = edit(
        contract_of(DECAY),
        lambda d: claim(d, "decay.order")["predicate"].update(levels=levels),
    )
    codes = {item.code for item in validate_contract(contract) if item.severity == "warning"}
    assert ("claim.levels_uneven" in codes) is warned
    assert not errors(contract)


def test_false_independence_names_what_is_shared():
    """Item 23 of the adversarial list: a shared dependency labelled independent."""
    contract = edit(
        contract_of(DECAY),
        lambda d: d["oracle_relationships"][0].update(asserted="INDEPENDENT_EVIDENCE_ROUTE"),
    )
    message = next(
        i.message for i in validate_contract(contract) if i.code == "oracle.false_relationship"
    )
    assert "PARTIALLY_DEPENDENT" in message
    assert "numpy" in message
