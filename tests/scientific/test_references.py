"""Check every reference against a separate derivation in high-precision arithmetic.

mpmath evaluates the equations to 50 digits here. None of this code is used by VeriPhys itself.
"""

import itertools

import mpmath
import numpy as np
import pytest
from support import EXAMPLES, contract_of

from veriphys.contracts.parser import read_contract
from veriphys.oracles.closed_form import damped_oscillator, damping_regime
from veriphys.oracles.registry import build_oracles
from veriphys.problems import build_problem
from veriphys.problems.points import CasePoint

mpmath.mp.dps = 50

REGIMES = {
    "undamped": (1.3, 0.0, 4.0),
    "underdamped": (1.3, 0.4, 4.0),
    "barely underdamped": (1.0, 3.9999999, 4.0),
    "critical": (1.0, 4.0, 4.0),
    "barely overdamped": (1.0, 4.0000001, 4.0),
    "overdamped": (0.7, 9.0, 4.0),
    "stiff": (0.5, 400.0, 2.0),
}


def exact_motion(mass, damping, stiffness, x0, v0, t):
    """exp(A t) applied to the initial state, with A the matrix of the first-order system."""
    m, c, k = (mpmath.mpf(value) for value in (mass, damping, stiffness))
    matrix = mpmath.matrix([[0, 1], [-k / m, -c / m]])
    state = mpmath.expm(matrix * mpmath.mpf(t), method="pade") * mpmath.matrix([x0, v0])
    return float(state[0]), float(state[1])


@pytest.mark.parametrize("name", REGIMES)
@pytest.mark.parametrize("start", [(1.0, 0.0), (0.0, 1.0), (-1.5, 2.5)])
def test_oscillator_closed_form(name, start):
    mass, damping, stiffness = REGIMES[name]
    times = np.array([0.0, 0.013, 0.4, 1.7, 6.0])
    values = damped_oscillator(times, mass, damping, stiffness, *start)
    expected = np.array([exact_motion(mass, damping, stiffness, *start, t) for t in times]).T
    scale = np.abs(expected).max(axis=1, keepdims=True)
    assert np.all(np.abs(values - expected) <= 2e-13 * scale)


def test_damping_regimes():
    assert damping_regime(1, 0, 4) == "underdamped"
    assert damping_regime(1, 4, 4) == "critical"
    assert damping_regime(1, 4.1, 4) == "overdamped"


@pytest.mark.parametrize("arguments", [(0, 1, 1), (1, -0.1, 1), (1, 1, 0), (-1, 1, 1)])
def test_closed_form_refuses_parameters_outside_its_domain(arguments):
    with pytest.raises(ValueError, match="needs mass > 0"):
        damped_oscillator(np.zeros(1), *arguments, 1.0, 0.0)


@pytest.mark.parametrize("name", REGIMES)
def test_energy_falls_at_the_rate_the_equation_implies(name):
    """dE/dt = -c v^2 for non-negative damping, so energy is constant only without damping."""
    mass, damping, stiffness = REGIMES[name]
    t = 4 * np.linspace(0, 1, 20001) ** 3  # fine near zero, where the stiff case moves fast
    x, v = damped_oscillator(t, mass, damping, stiffness, 1.0, -0.5)
    energy = 0.5 * mass * v**2 + 0.5 * stiffness * x**2
    assert np.all(np.diff(energy) <= 1e-14 * energy[0])
    power = damping * v**2
    dissipated = np.sum((power[1:] + power[:-1]) / 2 * np.diff(t))
    assert energy[0] - energy[-1] == pytest.approx(dissipated, rel=2e-3, abs=1e-13)


def corners(problem):
    """The nominal point and every corner of the input domain."""
    axes = list(problem.axes)
    yield problem.nominal()
    for chosen in itertools.product((0, 1), repeat=len(axes)):
        point = problem.nominal()
        for axis, side in zip(axes, chosen, strict=True):
            point = point.replace(axis, axis.maximum if side else axis.minimum)
        yield point


@pytest.mark.parametrize("case", ["harmonic-oscillator", "damped-oscillator"])
def test_oscillator_oracles_over_the_whole_domain(case):
    contract = contract_of(case)
    problem = build_problem(contract)
    oracles = build_oracles(contract, problem)
    for point in itertools.islice(corners(problem), 33):
        request = problem.request(point, resolution=23)
        values = request.parameters
        numbers = values["mass"], values.get("damping", 0.0), values["stiffness"]
        expected = np.array(
            [exact_motion(*numbers, *request.initial_state, t) for t in request.axis("t")]
        ).T
        scale = np.abs(expected).max(axis=1, keepdims=True) + 1e-3
        for name, oracle in oracles.items():
            limit = 1e-12 if name != "dop853" else 1e-10
            assert np.all(np.abs(oracle(request) - expected) <= limit * scale), (name, point)


def test_decay_oracles():
    contract = contract_of("exponential-decay")
    problem = build_problem(contract)
    for point in corners(problem):
        request = problem.request(point, resolution=9)
        rate, start = request.parameters["rate"], request.initial_state[0]
        expected = [float(start * mpmath.exp(-mpmath.mpf(rate) * t)) for t in request.axis("t")]
        for oracle in build_oracles(contract, problem).values():
            # DOP853 runs with an absolute tolerance of 1e-13, which matters for the tail only.
            np.testing.assert_allclose(oracle(request)[0], expected, rtol=1e-10, atol=1e-12)


def test_logistic_oracle_solves_its_equation():
    contract = read_contract(EXAMPLES / "contracts" / "logistic.yaml")
    problem = build_problem(contract)
    rate, capacity, start = mpmath.mpf("0.8"), mpmath.mpf(3), mpmath.mpf("0.5")

    def curve(t):
        return capacity / (1 + (capacity / start - 1) * mpmath.exp(-rate * t))

    for t in (0.3, 2.0, 5.0):
        assert abs(mpmath.diff(curve, t) - rate * curve(t) * (1 - curve(t) / capacity)) < 1e-30
    request = problem.request(problem.nominal(), resolution=7)
    oracle = build_oracles(contract, problem)["closed_form"]
    expected = [float(curve(t)) for t in request.axis("t")]
    np.testing.assert_allclose(oracle(request)[0], expected, rtol=1e-13)


# -- heat equation ------------------------------------------------------------------------------


def test_manufactured_heat_solution_satisfies_the_declared_problem():
    """Differentiate u* numerically to 50 digits and compare with the contract's source term."""
    contract = contract_of("heat-mms")
    problem = build_problem(contract)
    for point in corners(problem):
        p = {key: mpmath.mpf(value) for key, value in point.parameters.items()}

        def u(x, t, p=p):
            return (
                p["amplitude"]
                * mpmath.exp(-t / p["decay_time"])
                * mpmath.sin(mpmath.pi * x / p["length"])
            )

        request = problem.request(point, resolution=5)
        source = problem.evaluate_field(problem.source, request)
        for i, t in enumerate(request.axis("t")[:3]):
            for j, x in enumerate(request.axis("x")[1:-1], start=1):
                time_part = mpmath.diff(lambda s, x=x: u(x, s), t)
                space_part = mpmath.diff(lambda s, t=t: u(s, t), x, 2)
                expected = float(time_part - p["diffusivity"] * space_part)
                assert source[i, j] == pytest.approx(expected, rel=1e-12, abs=1e-12)
        assert u(0, 0.05) == 0 and abs(u(p["length"], 0.05)) < 1e-45


def test_crank_nicolson_route_converges_with_second_order():
    contract = contract_of("heat-mms")
    problem = build_problem(contract)
    oracles = build_oracles(contract, problem)
    errors = []
    for nodes in (11, 21, 41):
        request = problem.request(problem.nominal(), resolution=nodes)
        difference = oracles["crank_nicolson"](request) - oracles["manufactured"](request)
        errors.append(np.abs(difference).max())
    orders = np.log2(np.array(errors[:-1]) / np.array(errors[1:]))
    assert np.all((orders > 1.9) & (orders < 2.1)), orders


def test_time_step_follows_the_stability_rule():
    problem = build_problem(contract_of("heat-mms"))
    for point in corners(problem):
        x, t = problem.mesh(point)
        number = point.parameters["diffusivity"] * (t[1] - t[0]) / (x[1] - x[0]) ** 2
        assert 0 < number <= 0.4 + 1e-9


def test_scaling_relation_claimed_by_the_contract_is_exact():
    """Multiplying m, c and k by one factor leaves the motion unchanged."""
    contract = contract_of("damped-oscillator")
    problem = build_problem(contract)
    nominal = problem.nominal()
    oracle = build_oracles(contract, problem)["closed_form"]
    scaled = CasePoint(
        {key: 1.5 * value for key, value in nominal.parameters.items()}, nominal.initial
    )
    first, second = oracle(problem.request(nominal)), oracle(problem.request(scaled))
    np.testing.assert_allclose(first, second, rtol=0, atol=1e-13 * np.abs(first).max())
