"""Check a contract against itself before any candidate is judged by it.

VeriPhys solves the contract's own equations accurately and applies the frozen checks to that
solution. If it fails, the contract is at fault: a wrong oracle, a false invariant or a tolerance
that no correct program could meet. Catching this first avoids rejecting correct candidates.
"""

from __future__ import annotations

from typing import Any

import sympy

from veriphys.assurance.executor import PlanExecutor
from veriphys.contracts.expressions import Node, parse_expression, to_sympy
from veriphys.contracts.models import Contract, ExpressionOracle
from veriphys.errors import ContractError
from veriphys.mutation.engine import METHOD_SPECIFIC
from veriphys.mutation.operators import solution
from veriphys.planning.models import FrozenPlan
from veriphys.problems import CasePoint, DiffusionProblem, OdeSystem, build_problem
from veriphys.reporting.models import QualificationRecord
from veriphys.runners.local import ModelRunner

# Ten times the tolerance of the DOP853 oracle. With equal settings both would give identical
# numbers, and a limit that no program can meet would go unnoticed.
QUALIFICATION_RTOL = 1e-11
PRECISION = 40
EXACT = 1e-25
# The fractions of the interval at which symbolic residuals are evaluated.
PROBES = ("0.137", "0.5", "0.911")


def _table(names: set[str]) -> dict[str, Any]:
    return {name: sympy.Symbol(name, real=True) for name in names}


def _relative(expression: Any, scale: Any, values: dict[Any, Any]) -> float:
    residual = abs(sympy.N(expression.subs(values), PRECISION))
    size = abs(sympy.N(scale.subs(values), PRECISION))
    return float(residual / (1 + size))


def _values(table: dict[str, Any], numbers: dict[str, float]) -> dict[Any, Any]:
    return {table[name]: sympy.Rational(repr(value)) for name, value in numbers.items()}


def _ode_residual(system: OdeSystem, nodes: dict[str, Node], points: list[CasePoint]) -> float:
    names = {system.time, *system.parameter_symbols.values(), *system.initial_symbols.values()}
    table = _table(names)
    time = table[system.time]
    exact = {state: to_sympy(nodes[state], table) for state in system.states}
    full = {**table, **exact}
    grid = system.problem.grid
    start = sympy.Rational(repr(float(grid.start)))
    width = sympy.Rational(repr(float(grid.stop))) - start
    worst = 0.0
    for point in points:
        values = _values(table, system.environment(system.request(point)))
        for state in system.states:
            rate = to_sympy(system.derivatives[state], full)
            residual = sympy.diff(exact[state], time) - rate
            for probe in PROBES:
                at = {**values, time: start + sympy.Rational(probe) * width}
                worst = max(worst, _relative(residual, rate, at))
            initial = exact[state] - table[system.initial_symbols[state]]
            worst = max(worst, _relative(initial, sympy.Integer(0), {**values, time: start}))
    return worst


def _pde_residual(problem: DiffusionProblem, node: Node, points: list[CasePoint]) -> float:
    spec = problem.problem
    table = _table({spec.space, spec.time, *problem.parameter_symbols.values()})
    x, t = table[spec.space], table[spec.time]
    exact = to_sympy(node, table)
    source = to_sympy(problem.source, table)
    residual = sympy.diff(exact, t) - table[spec.diffusivity] * sympy.diff(exact, x, 2) - source
    length = table[spec.length]
    sides = (
        exact.subs(t, 0) - to_sympy(problem.initial, table),
        exact.subs(x, 0) - to_sympy(problem.left, table),
        exact.subs(x, length) - to_sympy(problem.right, table),
    )
    worst = 0.0
    for point in points:
        values = _values(table, problem.environment(problem.request(point)))
        for probe in PROBES:
            share = sympy.Rational(probe)
            at = {
                **values,
                x: share * values[length],
                t: share * sympy.Rational(repr(float(spec.grid.stop))),
            }
            worst = max(worst, _relative(residual, source, at))
            worst = max(worst, *(_relative(side, sympy.Integer(0), at) for side in sides))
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


def qualify(contract: Contract, plan: FrozenPlan) -> list[QualificationRecord]:
    """Return qualification results without raising."""
    records = qualify_oracle_expressions(contract, plan)
    runner = ModelRunner(solution(build_problem(contract), QUALIFICATION_RTOL))
    executor = PlanExecutor(contract, plan, runner)
    for item in executor.run(search=False, minimise=False, skip_kinds=METHOD_SPECIFIC):
        if item.mode == "search":
            continue
        ratio = item.observed / item.allowed if item.observed is not None and item.allowed else None
        records.append(
            QualificationRecord(
                check_id=item.check_id, status=item.status, ratio=ratio, summary=item.summary
            )
        )
    return records


def require_qualified(contract: Contract, plan: FrozenPlan) -> list[QualificationRecord]:
    """Raise if an accurate solution of the contract fails the contract's own checks."""
    records = qualify(contract, plan)
    bad = [item for item in records if item.status != "PASS"]
    if bad:
        listing = "; ".join(f"{item.check_id} is {item.status} ({item.summary})" for item in bad)
        raise ContractError(
            "the contract contradicts itself: an accurate solution of its own equations does not "
            f"pass its checks. Review the oracle, predicate or tolerance. {listing}"
        )
    return records
