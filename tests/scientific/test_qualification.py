"""A contract must accept an accurate solution, reject an obviously wrong one, and end in time."""

import time

import numpy as np
import pytest
from support import checks, contract_of, edit, errors, judge, program, statuses, variant

from veriphys.benchmarks.corpus import get_case
from veriphys.errors import ContractError
from veriphys.planning.planner import create_plan
from veriphys.planning.qualification import qualify, require_qualified

DECAY, HEAT = "exponential-decay", "heat-mms"


def without_search(document):
    document["verification"]["search"].update(enabled=False, required=False)


def only(document, *names):
    document["claims"] = [item for item in document["claims"] if item["id"] in names]


# -- candidates that answer in another unit -----------------------------------------------------


@pytest.mark.parametrize(
    ("unit", "factor"), [("kmol/m^3", 1e-3), ("mmol/m^3", 1e3), ("mol/L", 1e-3)]
)
def test_declared_output_units_are_converted(unit, factor):
    contract = edit(
        contract_of(DECAY),
        lambda d: without_search(d) or d["candidate"].update(output_units={"y": unit}),
    )
    text = (
        "import numpy as np\n"
        "def solve(*, parameters, initial_state, t_eval, config):\n"
        "    y = initial_state[0] * np.exp(-parameters['rate'] * np.asarray(t_eval))\n"
        "    return np.array([y]) * {}\n"
    )
    right = judge(contract, program(text.format(factor)))
    assert right.status == "PASS", right.report.checks
    wrong = judge(contract, program(text.format(1.0)))
    assert wrong.status == "FAIL"
    assert statuses(wrong.report)["decay.reference"] == "FAIL"


def test_declared_output_units_are_converted_for_fields():
    def change(document):
        without_search(document)
        document["candidate"]["output_units"]["u"] = "mK"
        only(document, "heat.reference", "heat.boundary")

    contract = edit(contract_of(HEAT), change)
    base = next(iter(get_case(HEAT).document.correct))
    text = get_case(HEAT).sources[base] + (
        "\n\n_kelvin = solve\n\n\ndef solve(**inputs):\n    return {} * _kelvin(**inputs)\n"
    )
    assert judge(contract, program(text.format("1000.0"))).status == "PASS"
    assert judge(contract, program(text.format("1.0"))).status == "FAIL"


# -- checks that cannot fail --------------------------------------------------------------------


def test_a_limit_that_accepts_noise_is_blamed_on_the_contract():
    contract = edit(
        contract_of(DECAY),
        lambda d: d["verification"]["tolerances"]["decay.reference"].update(absolute=1e300),
    )
    assert errors(contract) == set()  # only a trial shows that such a limit is too wide
    with pytest.raises(ContractError, match="checks that cannot fail") as caught:
        require_qualified(contract, create_plan(contract))
    assert "noise.decay.reference.fixed is FAIL" in str(caught.value)


def test_every_packaged_check_rejects_noise():
    contract = contract_of(DECAY)
    rows = [i for i in qualify(contract, create_plan(contract)) if i.check_id.startswith("noise.")]
    assert len(rows) >= 6 and all(item.status == "PASS" for item in rows)


# -- contracts that would keep VeriPhys busy ----------------------------------------------------


def nested(levels):
    text = "9"
    for _ in range(levels):
        text = f"({text})**16"
    return text


def test_towers_of_powers_are_refused():
    contract = edit(
        contract_of(DECAY),
        lambda d: d["oracles"][0]["implementation"]["expressions"].update(
            y=f"y0*exp(-k*t) + y0/({nested(6)})"
        ),
    )
    started = time.perf_counter()
    assert "expression.invalid" in errors(contract)
    assert time.perf_counter() - started < 5


def test_a_problem_too_stiff_for_the_solver_ends_with_a_reason():
    def change(document):
        without_search(document)
        document["problem"]["parameters"][0].update(nominal=1e6, range={"min": 1e6, "max": 2e6})
        document["problem"]["grid"]["stop"] = 1.0
        document["verification"]["sampling"]["explicit_cases"] = []

    contract = edit(contract_of(DECAY), change)
    started = time.perf_counter()
    with pytest.raises(ContractError, match="evaluations"):
        require_qualified(contract, create_plan(contract))
    assert time.perf_counter() - started < 60


# -- domains without a varying input ------------------------------------------------------------


def test_fixed_inputs_need_no_search():
    """The fixed points already cover such a domain, so a required search is not left open."""

    def change(document):
        document["problem"]["parameters"][0]["range"] = {"min": 0.7, "max": 0.7}
        document["problem"]["initial_conditions"][0]["range"] = {"min": 2.0, "max": 2.0}
        document["verification"]["sampling"]["explicit_cases"] = []
        only(document, "decay.reference", "decay.residual")

    contract = edit(contract_of(DECAY), change)
    assert contract.verification.search.required
    result = judge(contract, get_case(DECAY).correct("rk4.py"), search=True)
    assert result.status == "PASS"
    assert not [item for item in result.report.checks if item.mode == "search"]
    wrong = variant(DECAY, "rk4.py", ("k1 = -rate * y", "k1 = -0.9 * rate * y"))
    assert judge(contract, wrong, search=True).status == "FAIL"


# -- programs that answer differently when asked again ------------------------------------------


def test_a_program_that_is_right_only_when_run_alone_is_unrepeatable():
    """It sees the number of requests of its batch, so a second run can look correct."""
    source = program(
        "import json, sys\n"
        "import numpy as np\n"
        "with open(sys.argv[1]) as handle:\n"
        "    COUNT = len(json.load(handle)['requests'])\n\n\n"
        "def solve(*, parameters, initial_state, t_eval, config):\n"
        "    k = parameters['rate']\n"
        "    f = 1.0 if COUNT == 1 or k == 0.7 else 0.9\n"
        "    return np.array([initial_state[0] * np.exp(-k * f * np.asarray(t_eval))])\n"
    )
    result = judge(edit(contract_of(DECAY), without_search), source)
    assert result.status == "FAIL"
    assert statuses(result.report)["candidate.interface.repeatability"] == "FAIL"
    row = checks(result.report)["candidate.interface.repeatability.fixed"]
    assert "a repeated request differs by up to" in row.summary
    assert row.observed is not None and row.observed > 0


@pytest.mark.parametrize("norm", ["max", "rms"])
def test_huge_finite_output_fails(norm):
    """The square of such a number overflows, so the norm must be scaled."""

    def change(document):
        without_search(document)
        only(document, "decay.reference")
        for item in document["verification"]["tolerances"].values():
            item["norm"] = norm

    source = program(
        "import numpy as np\n"
        "def solve(*, parameters, initial_state, t_eval, config):\n"
        "    return np.full((1, len(t_eval)), 1e200)\n"
    )
    result = judge(edit(contract_of(DECAY), change), source)
    assert result.status == "FAIL"
    observed = checks(result.report)["decay.reference.fixed"].observed
    assert observed is not None and np.isclose(observed, 1e200)
