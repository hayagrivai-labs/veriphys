"""Known-good and known-bad models with the verdict every validator must give them.

These controls are kept outside the validators. A validator is only as trustworthy as its behaviour
here, and the suite in :mod:`veriphys.meta.suite` breaks validators on purpose to see whether the
controls notice.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Literal

import numpy as np

from veriphys.assurance.evaluation import evaluate_points
from veriphys.benchmarks.corpus import get_case
from veriphys.contracts.expressions import Bin, Num
from veriphys.contracts.models import Claim, Contract, OdeProblem
from veriphys.mutation.operators import solution
from veriphys.obligations.compiler import implicit_claim
from veriphys.oracles.registry import build_oracles
from veriphys.planning.models import FrozenPlan, PlannedCheck
from veriphys.planning.planner import create_plan
from veriphys.problems import DiffusionProblem, OdeSystem, ProblemView, build_problem
from veriphys.problems.solvers import solve_diffusion_crank_nicolson, solve_ode_dop853
from veriphys.runners.base import ExecutionSession
from veriphys.runners.local import ModelFunction, ModelRunner
from veriphys.runners.protocol import ExecutionRequest, FloatArray
from veriphys.validators.base import CheckContext, Validator

Verdict = Literal["PASS", "FAIL", "INCONCLUSIVE"]


def reduced(name: str) -> Contract:
    """A packaged contract with few points and no search, so that the suite stays fast."""
    contract = get_case(name).contract
    policy = contract.verification
    return contract.model_copy(
        update={
            "verification": policy.model_copy(
                update={
                    "sampling": policy.sampling.model_copy(
                        update={"boundary_cases": False, "quasi_random_cases": 2}
                    ),
                    "search": policy.search.model_copy(
                        update={"enabled": False, "required": False}
                    ),
                }
            )
        }
    )


@dataclass(frozen=True)
class Bench:
    """A reduced contract with everything needed to evaluate single validators."""

    contract: Contract
    plan: FrozenPlan
    problem: ProblemView
    contexts: dict[str, tuple[PlannedCheck, CheckContext]]
    exact: ModelFunction


def memoised(function: ModelFunction) -> ModelFunction:
    """Remember outputs, because many seeded defects are judged on the same runs."""
    known: dict[str, FloatArray] = {}

    def wrapper(request: ExecutionRequest) -> FloatArray:
        if request.digest not in known:
            known[request.digest] = function(request)
        return known[request.digest].copy()

    return wrapper


@lru_cache(maxsize=4)
def bench(name: str) -> Bench:
    contract = reduced(name)
    plan = create_plan(contract)
    problem = build_problem(contract)
    oracles = build_oracles(contract, problem)
    claims: dict[str, Claim] = {item.id: item for item in contract.claims}
    claims[implicit_claim().id] = implicit_claim()
    contexts: dict[str, tuple[PlannedCheck, CheckContext]] = {}
    for check in plan.checks:
        if check.kind != "output_conformance":
            oracle = oracles[check.oracle_ids[0]] if check.oracle_ids else None
            context = CheckContext(problem, claims[check.claim_id], check.tolerance, oracle)
            contexts.setdefault(check.kind, (check, context))
    return Bench(contract, plan, problem, contexts, memoised(solution(problem)))


def fixed_step(problem: OdeSystem, order: Literal[1, 4]) -> ModelFunction:
    """A textbook method that honours ``max_step``: explicit Euler or classical Runge-Kutta."""

    def function(request: ExecutionRequest) -> FloatArray:
        rate = problem.rhs(problem.environment(request))
        times = request.axis("t")
        largest = float(request.config["max_step"])
        values = np.empty(request.shape)
        y = np.array(request.initial_state)
        values[:, 0] = y
        for index in range(1, len(times)):
            width = times[index] - times[index - 1]
            steps = max(1, int(np.ceil(width / largest - 1e-9)))
            h = width / steps
            for number in range(steps):
                t = times[index - 1] + number * h
                k1 = np.asarray(rate(t, y))
                if order == 1:
                    y = y + h * k1
                    continue
                k2 = np.asarray(rate(t + h / 2, y + h / 2 * k1))
                k3 = np.asarray(rate(t + h / 2, y + h / 2 * k2))
                k4 = np.asarray(rate(t + h, y + h * k3))
                y = y + h / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
            values[:, index] = y
        return values

    return function


def altered(
    exact: ModelFunction, change: Callable[[ExecutionRequest, FloatArray], FloatArray]
) -> ModelFunction:
    """The accurate solution with a defect applied to its output."""
    return memoised(lambda request: change(request, exact(request)))


@dataclass(frozen=True)
class Control:
    """One model and the verdict that a working validator of ``kind`` must return."""

    name: str
    case: str
    kind: str
    function: ModelFunction
    expected: Verdict
    context: CheckContext | None = None


def _scale_last(_request: ExecutionRequest, values: FloatArray) -> FloatArray:
    values[-1, 1:] *= 1.01
    return values


def _grow(request: ExecutionRequest, values: FloatArray) -> FloatArray:
    factor = 1 + 0.5 * np.asarray(request.axis("t"))
    result: FloatArray = values * factor
    return result


def _offset_last(_request: ExecutionRequest, values: FloatArray) -> FloatArray:
    values[-1] += 0.01
    return values


def _noise(request: ExecutionRequest, values: FloatArray) -> FloatArray:
    return values + 1e-10 * request.replicate


def _ignore_inputs(problem: ProblemView, exact: ModelFunction) -> ModelFunction:
    nominal = problem.nominal().parameters

    def function(request: ExecutionRequest) -> FloatArray:
        frozen = ExecutionRequest(
            request.adapter,
            dict(nominal),
            request.initial_state,
            request.axes,
            request.config,
            request.shape,
        )
        return exact(frozen)

    return function


def _extra_acceleration(system: OdeSystem) -> ModelFunction:
    """A small error in the velocity equation only.

    Over one sample interval it moves the velocity beyond its limit but the displacement, which
    sees it multiplied by half the interval, stays within. Without this control, a residual check
    that forgets its last component goes unnoticed.
    """
    derivatives = {**system.derivatives, "v": Bin("+", system.derivatives["v"], Num(2e-4))}
    return lambda request: solve_ode_dop853(system, request, derivatives)


def _inconsistent_units() -> CheckContext:
    """The damped oscillator with its spring stiffness declared in the wrong unit."""
    contract = bench("damped-oscillator").contract
    problem = contract.problem
    if not isinstance(problem, OdeProblem):
        raise TypeError("the damped oscillator is an ODE problem")
    parameters = tuple(
        item.model_copy(update={"unit": "N/m^2"}) if item.name == "stiffness" else item
        for item in problem.parameters
    )
    broken = contract.model_copy(
        update={"problem": problem.model_copy(update={"parameters": parameters})}
    )
    claim = next(c for c in broken.claims if c.predicate.kind == "dimensional_consistency")
    return CheckContext(build_problem(broken), claim, None, None)


@lru_cache(maxsize=1)
def controls() -> tuple[Control, ...]:
    """Positive and negative controls for every validator."""
    ode, pde = "damped-oscillator", "heat-mms"
    system, field = bench(ode).problem, bench(pde).problem
    if not isinstance(system, OdeSystem) or not isinstance(field, DiffusionProblem):
        raise TypeError("the packaged cases changed their domain")
    exact, exact_field = bench(ode).exact, bench(pde).exact
    defects: dict[str, Any] = {
        "reference_agreement": _scale_last,
        "differential_agreement": _scale_last,
        "residual_bound": _scale_last,
        "initial_condition": _offset_last,
        "invariant": _grow,
        "metamorphic_relation": _offset_last,
        "stability_or_domain": _grow,
        "repeatability": _noise,
    }
    rows = []
    for kind, change in defects.items():
        rows.append(Control("accurate solution", ode, kind, exact, "PASS"))
        rows.append(Control(change.__name__.strip("_"), ode, kind, altered(exact, change), "FAIL"))
    pushed = memoised(_extra_acceleration(system))
    runge_kutta, euler = memoised(fixed_step(system, 4)), memoised(fixed_step(system, 1))
    insensitive = _ignore_inputs(system, exact)
    rows += [
        Control("extra acceleration", ode, "residual_bound", pushed, "FAIL"),
        Control("classical Runge-Kutta", ode, "convergence_order", runge_kutta, "PASS"),
        Control("explicit Euler", ode, "convergence_order", euler, "FAIL"),
        Control("accurate solution", ode, "parameter_sensitivity", exact, "PASS"),
        Control("ignores inputs", ode, "parameter_sensitivity", insensitive, "FAIL"),
        Control("consistent units", ode, "dimensional_consistency", exact, "PASS"),
        Control(
            "stiffness in N/m^2", ode, "dimensional_consistency", exact, "FAIL",
            _inconsistent_units(),
        ),
    ]  # fmt: skip

    def coarse(request: ExecutionRequest) -> FloatArray:
        return solve_diffusion_crank_nicolson(field, request, refine=1)

    def warm_end(_request: ExecutionRequest, values: FloatArray) -> FloatArray:
        values[1:, -1] += 0.01
        return values

    def late(_request: ExecutionRequest, values: FloatArray) -> FloatArray:
        values[-1] = values[-2]
        return values

    def offset(_request: ExecutionRequest, values: FloatArray) -> FloatArray:
        return values + 0.01

    for kind in ("boundary_condition", "residual_bound", "convergence_order"):
        rows.append(Control("Crank-Nicolson", pde, kind, memoised(coarse), "PASS"))
    rows += [
        Control("warm end", pde, "boundary_condition", altered(exact_field, warm_end), "FAIL"),
        Control("repeated level", pde, "residual_bound", altered(exact_field, late), "FAIL"),
        Control("constant error", pde, "convergence_order", altered(exact_field, offset), "FAIL"),
    ]
    return tuple(rows)


def verdict(validator: Validator, control: Control) -> Verdict:
    """Apply one validator to one control at the points of the reduced plan."""
    check, context = bench(control.case).contexts[control.kind]
    session = ExecutionSession(
        ModelRunner(control.function, bench(control.case).problem.output_scale),
        max_cases=1000,
        max_seconds=300,
    )
    points = [item.to_point() for item in check.points]
    results = evaluate_points(validator, control.context or context, points, session)
    statuses = {item.status for item in results}
    if "FAIL" in statuses:
        return "FAIL"
    return "INCONCLUSIVE" if "INCONCLUSIVE" in statuses else "PASS"


def surprises(validator: Validator, kind: str, case: str) -> list[str]:
    """Return every control on which the validator does not behave as required."""
    found = []
    for control in controls():
        if (control.kind, control.case) == (kind, case):
            actual = verdict(validator, control)
            if actual != control.expected:
                found.append(f"{control.name}: expected {control.expected}, got {actual}")
    return found
