"""Trusted oracles that a contract may name, and evaluation of any contract oracle.

Candidate directories are never searched for oracles. Installed code can add one with
:func:`register_oracle` before it loads a contract that names it.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np

from veriphys.canonical import digest
from veriphys.contracts.expressions import compile_expression, parse_expression
from veriphys.contracts.models import DIMENSIONS, Bounds, BuiltinOracle, Contract, Oracle
from veriphys.errors import ContractError
from veriphys.oracles.closed_form import damped_oscillator
from veriphys.problems import DiffusionProblem, OdeSystem, ProblemView
from veriphys.problems.solvers import (
    solve_diffusion_crank_nicolson,
    solve_ode_dop853,
    solve_ode_matrix_exponential,
)
from veriphys.runners.protocol import ExecutionRequest, FloatArray

CONTRACT_EQUATIONS = "contract:equations"
CONTRACT_CONDITIONS = "contract:initial-and-boundary-data"
CONTRACT_PARAMETERS = "contract:parameter-values"
CONTRACT_TOLERANCES = "contract:tolerances"


@dataclass(frozen=True)
class OracleProvider:
    """A trusted oracle and the dependencies it is known to have.

    ``known`` lists dependencies by dimension. A contract can add to them and cannot hide them.
    ``kind`` must be repeated by the contract. ``parameters`` names the parameters the oracle reads
    and the values for which it is defined; a contract must not allow others.
    """

    name: str
    version: str
    domain: str
    summary: str
    evaluate: Callable[[Any, ExecutionRequest], FloatArray]
    known: dict[str, tuple[str, ...]]
    kind: Literal["analytical", "manufactured", "numerical"]
    parameters: Mapping[str, Bounds] = field(default_factory=dict)
    states: tuple[str, ...] = ()


def _oscillator(_system: OdeSystem, request: ExecutionRequest) -> FloatArray:
    p = request.parameters
    times = np.asarray(request.axis("t"))
    x0, v0 = request.initial_state
    return damped_oscillator(times - times[0], p["mass"], p["damping"], p["stiffness"], x0, v0)


def _known(**specific: tuple[str, ...]) -> dict[str, tuple[str, ...]]:
    """Every oracle evaluated here reads its inputs from the contract."""
    return {
        "parameters": (CONTRACT_PARAMETERS,),
        "conditions": (CONTRACT_CONDITIONS,),
        "tolerances": (CONTRACT_TOLERANCES,),
        "datasets": (),
        **specific,
    }


_PACKAGED = (
    OracleProvider(
        "ode.damped_oscillator.closed_form",
        "1.0.0",
        "ode",
        "Closed-form damped oscillator for all damping regimes.",
        _oscillator,
        _known(
            equations=("derivation:linear-oscillator-characteristic-roots",),
            implementation=("veriphys.oracles.closed_form",),
            libraries=("numpy",),
            discretisation=(),
        ),
        "analytical",
        {"mass": Bounds(gt=0), "damping": Bounds(gte=0), "stiffness": Bounds(gt=0)},
        ("x", "v"),
    ),
    OracleProvider(
        "ode.numerical.dop853",
        "1.0.0",
        "ode",
        "Integrates the contract's own derivative expressions with SciPy DOP853.",
        solve_ode_dop853,
        _known(
            equations=(CONTRACT_EQUATIONS,),
            implementation=("scipy.integrate.DOP853",),
            libraries=("numpy", "scipy"),
            discretisation=("explicit Runge-Kutta 8(5,3), adaptive step",),
        ),
        "numerical",
    ),
    OracleProvider(
        "ode.linear.matrix_exponential",
        "1.0.0",
        "ode",
        "Propagates an autonomous linear system with the matrix exponential.",
        solve_ode_matrix_exponential,
        _known(
            equations=(CONTRACT_EQUATIONS,),
            implementation=("scipy.linalg.expm",),
            libraries=("numpy", "scipy"),
            discretisation=("matrix exponential, scaling and squaring",),
        ),
        "numerical",
    ),
    OracleProvider(
        "pde.diffusion_1d.crank_nicolson",
        "1.0.0",
        "pde",
        "Crank-Nicolson solution of the contract's diffusion problem on a finer mesh.",
        solve_diffusion_crank_nicolson,
        _known(
            equations=(CONTRACT_EQUATIONS,),
            implementation=("veriphys.problems.solvers.crank_nicolson",),
            libraries=("numpy", "scipy"),
            discretisation=("Crank-Nicolson in time, second-order central in space",),
        ),
        "numerical",
    ),
)
BUILTINS: dict[str, OracleProvider] = {item.name: item for item in _PACKAGED}


def register_oracle(provider: OracleProvider) -> None:
    """Add a trusted oracle. A name can be used only once."""
    if provider.name in BUILTINS:
        raise ContractError(f"an oracle named {provider.name!r} is already registered")
    BUILTINS[provider.name] = provider


def has_added_oracles() -> bool:
    return len(BUILTINS) > len(_PACKAGED)


def registry_snapshot() -> list[dict[str, str]]:
    """Describe the trusted oracle registry for a plan."""
    snapshot = []
    for item in sorted(BUILTINS.values(), key=lambda entry: entry.name):
        known = {key: list(value) for key, value in item.known.items()}
        facts = {"name": item.name, "version": item.version, "known": known}
        snapshot.append({"id": item.name, "version": item.version, "digest": digest(facts)})
    return snapshot


def effective_provenance(oracle: Oracle) -> dict[str, tuple[str, ...] | None]:
    """Merge declared provenance with facts the registry knows.

    A contract can add dependencies of a built-in oracle but cannot hide the recorded ones.
    """
    merged: dict[str, tuple[str, ...] | None] = {
        name: getattr(oracle.provenance, name) for name in DIMENSIONS
    }
    if isinstance(oracle.implementation, BuiltinOracle):
        builtin = BUILTINS.get(oracle.implementation.name)
        for name, known in (builtin.known if builtin else {}).items():
            merged[name] = tuple(sorted(set(known) | set(merged[name] or ())))
    return merged


class OracleEvaluator:
    """Evaluates one oracle of a contract on execution requests, with a small cache."""

    def __init__(self, problem: ProblemView, oracle: Oracle, deadline: float | None = None) -> None:
        self.problem = problem
        self.oracle = oracle
        self.deadline = deadline
        self._cache: dict[str, FloatArray] = {}
        self._builtin: OracleProvider | None = None
        if isinstance(oracle.implementation, BuiltinOracle):
            self._builtin = BUILTINS.get(oracle.implementation.name)
            if self._builtin is None or self._builtin.domain != problem.domain:
                raise ContractError(f"oracle {oracle.id!r} names no built-in for this domain")
        else:
            self._nodes = {
                name: parse_expression(text)
                for name, text in oracle.implementation.expressions.items()
            }

    def __call__(self, request: ExecutionRequest) -> FloatArray:
        """Return reference values in contract units, or raise if they are not finite."""
        key = request.digest
        if key not in self._cache:
            if self.deadline is not None and time.monotonic() > self.deadline:
                raise ContractError(f"oracle {self.oracle.id!r} exceeds the time budget")
            try:
                values = self._compute(request)
            except (ArithmeticError, ValueError) as exc:
                raise ContractError(f"oracle {self.oracle.id!r} failed: {exc}") from exc
            if values.shape != request.shape or not np.isfinite(values).all():
                raise ContractError(f"oracle {self.oracle.id!r} is not finite on the domain")
            if len(self._cache) >= 1024:
                self._cache.clear()
            self._cache[key] = values
        return self._cache[key]

    def _compute(self, request: ExecutionRequest) -> FloatArray:
        if self._builtin is not None:
            return self._builtin.evaluate(self.problem, request)
        if isinstance(self.problem, DiffusionProblem):
            return self.problem.evaluate_field(self._nodes[self.problem.problem.field], request)
        env = self.problem.environment(request)
        env[self.problem.time] = np.asarray(request.axis("t"))
        with np.errstate(all="ignore"):
            rows = [
                np.broadcast_to(compile_expression(self._nodes[state])(env), (request.shape[1],))
                for state in self.problem.states
            ]
        return np.array(rows, dtype=np.float64)


def build_oracles(
    contract: Contract, problem: ProblemView, deadline: float | None = None
) -> dict[str, OracleEvaluator]:
    """Create evaluators for every oracle of a contract.

    After ``deadline``, a reading of ``time.monotonic``, they refuse to compute new values.
    """
    return {item.id: OracleEvaluator(problem, item, deadline) for item in contract.oracles}
