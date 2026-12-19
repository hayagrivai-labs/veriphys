"""Check a contract against itself before any candidate is judged by it.

VeriPhys solves the contract's own equations accurately and applies the frozen checks to that
solution. If it fails, the contract is at fault: a wrong oracle, a false invariant or a tolerance
that no correct program could meet. Catching this first avoids rejecting correct candidates.

The opposite mistake is a check that nothing can fail. So each check is also applied to noise as
large as the solution, and a contract with a check that accepts it is refused.
"""

from __future__ import annotations

import time
from typing import Any

import numpy as np

from veriphys.assurance.executor import PlanExecutor
from veriphys.contracts.expressions import Node, parse_expression
from veriphys.contracts.models import Contract, ExpressionOracle
from veriphys.contracts.precise import constant, jet, number, variable
from veriphys.errors import ContractError
from veriphys.mutation.engine import METHOD_SPECIFIC
from veriphys.mutation.operators import solution
from veriphys.oracles.registry import OracleEvaluator, build_oracles
from veriphys.planning.models import FrozenPlan
from veriphys.problems import CasePoint, DiffusionProblem, OdeSystem, build_problem
from veriphys.reporting.build import NOISE_PREFIX
from veriphys.reporting.models import QualificationRecord
from veriphys.runners.local import ModelFunction, ModelRunner
from veriphys.runners.protocol import ExecutionRequest, FloatArray

# Ten times the tolerance of the DOP853 oracle. With equal settings both would give identical
# numbers, and a limit that no program can meet would go unnoticed.
QUALIFICATION_RTOL = 1e-11
# Largest residual of an exact solution. The arithmetic has 50 digits.
EXACT = 1e-25
# The fractions of the interval at which residuals are evaluated.
PROBES = ("0.137", "0.5", "0.911")
# Points per check for the noise control. One could be uninformative, for example a zero solution.
NOISE_POINTS = 3
# These do not look at the size of the output, or may be wide on purpose.
MAY_PASS_NOISE = frozenset(
    {"dimensional_consistency", "output_conformance", "repeatability", "stability_or_domain"}
)


def _relative(residual: Any, scale: Any = 0) -> float:
    return float(abs(residual) / (1 + abs(scale)))


def _ode_residual(system: OdeSystem, nodes: dict[str, Node], points: list[CasePoint]) -> float:
    grid = system.problem.grid
    start = number(float(grid.start))
    width = number(float(grid.stop)) - start
    worst = 0.0
    for point in points:
        numbers = system.environment(system.request(point))
        known = {name: constant(number(float(value))) for name, value in numbers.items()}
        for probe in PROBES:
            at = {**known, system.time: variable(start + number(probe) * width)}
            exact = {state: jet(nodes[state], at) for state in system.states}
            for state in system.states:
                rate = jet(system.derivatives[state], {**at, **exact})[0]
                worst = max(worst, _relative(exact[state][1] - rate, rate))
        at = {**known, system.time: constant(start)}
        for state in system.states:
            declared = known[system.initial_symbols[state]][0]
            worst = max(worst, _relative(jet(nodes[state], at)[0] - declared))
    return worst


def _pde_residual(problem: DiffusionProblem, node: Node, points: list[CasePoint]) -> float:
    spec = problem.problem
    zero = number("0")
    worst = 0.0
    for point in points:
        numbers = problem.environment(problem.request(point))
        known = {name: constant(number(float(value))) for name, value in numbers.items()}
        length, diffusivity = known[spec.length][0], known[spec.diffusivity][0]

        def value(expression: Node, x: Any, t: Any, known: Any = known) -> Any:
            return jet(expression, {**known, spec.space: x, spec.time: t})

        for probe in PROBES:
            x, t = number(probe) * length, number(probe) * number(float(spec.grid.stop))
            rate = value(node, constant(x), variable(t))[1]
            curvature = value(node, variable(x), constant(t))[2]
            source = value(problem.source, constant(x), constant(t))[0]
            worst = max(worst, _relative(rate - diffusivity * curvature - source, source))
            for expected, at_x, at_t in (
                (problem.initial, x, zero), (problem.left, zero, t), (problem.right, length, t),
            ):  # fmt: skip
                side = (constant(at_x), constant(at_t))
                worst = max(worst, _relative(value(node, *side)[0] - value(expected, *side)[0]))
    return worst


def qualify_oracle_expressions(contract: Contract, plan: FrozenPlan) -> list[QualificationRecord]:
    """Substitute each closed-form expression into the declared equations, to 40 digits."""
    problem = build_problem(contract)
    chosen = [item.to_point() for check in plan.checks for item in check.points]
    points = [problem.nominal(), *chosen[1:4]]
    records = []
    for oracle in contract.oracles:
        if not isinstance(oracle.implementation, ExpressionOracle):
            continue
        nodes = {
            name: parse_expression(text) for name, text in oracle.implementation.expressions.items()
        }
        if isinstance(problem, OdeSystem):
            worst = _ode_residual(problem, nodes, points)
        else:
            worst = _pde_residual(problem, nodes[problem.problem.field], points)
        good = worst <= EXACT
        records.append(
            QualificationRecord(
                check_id=f"oracle.{oracle.id}.symbolic_residual",
                status="PASS" if good else "FAIL",
                ratio=None,
                summary=(
                    f"largest relative residual of the closed form in the declared problem: "
                    f"{worst:.3g} (limit {EXACT:g})"
                ),
            )
        )
    return records


def noise(exact: ModelFunction) -> ModelFunction:
    """An obviously wrong model: the accurate solution plus random errors of its own size.

    Errors lie between one and two times the largest value of the component, with random sign, and
    differ between requests. The generator is seeded by the request, so a run can be repeated.
    """

    def function(request: ExecutionRequest) -> FloatArray:
        values = exact(request)
        random = np.random.default_rng(int(request.digest[-16:], 16))
        whole = len(request.axes) > 1  # a field is one component; ODE states are rows
        size = np.max(np.abs(values), axis=None if whole else 1, keepdims=True)
        size = np.where(size > 0, size, float(np.max(np.abs(values))) or 1.0)
        signs = random.choice([-1.0, 1.0], values.shape)
        return np.asarray(values + size * signs * random.uniform(1.0, 2.0, values.shape))

    return function


def _rejects_noise(
    contract: Contract,
    plan: FrozenPlan,
    exact: ModelFunction,
    oracles: dict[str, OracleEvaluator],
) -> list[QualificationRecord]:
    """Apply each check to noise at a few of its points. A check that passes cannot fail."""
    few = plan.model_copy(
        update={
            "checks": tuple(
                item.model_copy(update={"points": item.points[:NOISE_POINTS]})
                for item in plan.checks
                if item.kind not in MAY_PASS_NOISE
            )
        }
    )
    runner = ModelRunner(noise(exact), build_problem(contract).output_scale, "noise")
    executor = PlanExecutor(contract, few, runner, oracles=oracles)
    return [
        QualificationRecord(
            check_id=f"{NOISE_PREFIX}{item.check_id}",
            status="FAIL" if item.status == "PASS" else "PASS",
            ratio=None,
            summary=(
                f"accepts noise as large as the solution: {item.summary}"
                if item.status == "PASS"
                else "does not accept noise as large as the solution"
            ),
        )
        for item in executor.run(search=False, minimise=False, skip_kinds=METHOD_SPECIFIC)
        if item.mode == "fixed"
    ]


def qualify(contract: Contract, plan: FrozenPlan) -> list[QualificationRecord]:
    """Return qualification results without raising, within the time budget of the plan."""
    records = qualify_oracle_expressions(contract, plan)
    problem = build_problem(contract)
    oracles = build_oracles(contract, problem, time.monotonic() + plan.budgets.max_seconds)
    exact = _remembered(solution(problem, QUALIFICATION_RTOL))
    runner = ModelRunner(exact, problem.output_scale)
    executor = PlanExecutor(contract, plan, runner, oracles=oracles)
    for item in executor.run(search=False, minimise=False, skip_kinds=METHOD_SPECIFIC):
        if item.mode == "search":
            continue
        ratio = item.observed / item.allowed if item.observed is not None and item.allowed else None
        records.append(
            QualificationRecord(
                check_id=item.check_id, status=item.status, ratio=ratio, summary=item.summary
            )
        )
    if all(item.status == "PASS" for item in records):
        records += _rejects_noise(contract, plan, exact, oracles)
    return records


def _remembered(function: ModelFunction) -> ModelFunction:
    """Solve each request once, and stop solving after the first failure.

    One input without an accurate solution is enough to refuse the contract, and a failed attempt
    is the most expensive kind. The caller must not change the returned array.
    """
    known: dict[str, FloatArray] = {}
    failures: list[ArithmeticError] = []

    def wrapper(request: ExecutionRequest) -> FloatArray:
        if failures:
            raise failures[0]
        if request.digest not in known:
            try:
                known[request.digest] = function(request)
            except ArithmeticError as exc:
                failures.append(exc)
                raise
        return known[request.digest]

    return wrapper


def require_qualified(contract: Contract, plan: FrozenPlan) -> list[QualificationRecord]:
    """Raise if the contract rejects an accurate solution of itself, or accepts noise."""
    records = qualify(contract, plan)
    bad = [item for item in records if item.status != "PASS"]
    if not bad:
        return records
    listing = "; ".join(f"{item.check_id} is {item.status} ({item.summary})" for item in bad)
    if any(item.check_id.startswith(NOISE_PREFIX) for item in bad):
        raise ContractError(
            "the contract has checks that cannot fail. Review the predicate or tolerance. "
            + listing
        )
    raise ContractError(
        "the contract contradicts itself: an accurate solution of its own equations does not "
        f"pass its checks. Review the oracle, predicate or tolerance. {listing}"
    )
