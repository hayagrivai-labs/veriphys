"""Semantic mutation operators on the contract's equations.

An operator changes the declared model in one scientifically meaningful way and realises the
defective model with a trusted solver. No Python source is rewritten, and no candidate runs. The
question is whether the frozen checks would notice a program with that defect.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import ClassVar

import numpy as np

from veriphys.contracts.expressions import (
    Bin,
    Neg,
    Node,
    Num,
    Pow,
    Sym,
    additive_terms,
    join_terms,
    substitute,
    symbols,
    to_text,
)
from veriphys.contracts.precise import constant, jet, number
from veriphys.errors import ExpressionError, PlanError
from veriphys.problems import DiffusionProblem, OdeSystem, ProblemView
from veriphys.problems.solvers import (
    SolverFailure,
    solve_diffusion_crank_nicolson,
    solve_ode_dop853,
)
from veriphys.runners.local import ModelFunction
from veriphys.runners.protocol import ExecutionRequest, FloatArray

PROBE_SEED = 20260101
PROBE_POINTS = 24


@dataclass(frozen=True)
class ModelMutant:
    """One defective model. ``equivalent`` explains why it cannot be told apart, if so."""

    id: str
    operator: str
    description: str
    function: ModelFunction
    equivalent: str | None = None


class MutationOperator(ABC):
    """Plugin protocol for a family of defects."""

    id: ClassVar[str]
    version: ClassVar[str] = "1.0.0"
    domains: ClassVar[frozenset[str]]
    summary: ClassVar[str]

    @abstractmethod
    def generate(self, problem: ProblemView) -> list[ModelMutant]:
        """Return mutants in a deterministic order."""


def solution(problem: ProblemView, rtol: float = 1e-12) -> ModelFunction:
    """The unmutated model: an accurate solution of the contract's own equations.

    ``rtol`` applies to ODEs only.
    """
    if isinstance(problem, OdeSystem):
        return lambda request: solve_ode_dop853(problem, request, rtol=rtol, atol=rtol / 10)
    return lambda request: solve_diffusion_crank_nicolson(problem, request)


def _same_expression(problem: OdeSystem, first: Node, second: Node) -> bool:
    """Whether two expressions agree to 40 digits at random points of either sign.

    Expressions of this grammar are piecewise analytic, so two different ones agree at all of
    these points only with negligible probability. Parameters that cannot vary get their value.
    """
    fixed = {
        problem.parameter_symbols[axis.name]: Num(axis.nominal)
        for axis in problem.axes
        if axis.group == "parameters" and axis.width == 0
    }
    left, right = substitute(first, fixed), substitute(second, fixed)
    names = sorted(symbols(left) | symbols(right))
    values = np.random.default_rng(PROBE_SEED).uniform(0.3, 1.7, (PROBE_POINTS, len(names) + 1))
    signs = np.random.default_rng(PROBE_SEED + 1).choice([-1.0, 1.0], values.shape)
    compared = 0
    for row in values * signs:
        at = {name: constant(number(float(x))) for name, x in zip(names, row, strict=False)}
        try:
            a, b = jet(left, at)[0], jet(right, at)[0]
        except ExpressionError:
            continue  # not defined here, for example the logarithm of a negative number
        compared += 1
        if abs(a - b) > 1e-40 * (1 + abs(a)):
            return False
    return compared >= 3


def _rhs_mutant(
    problem: OdeSystem, operator: str, label: str, state: str, node: Node, text: str
) -> ModelMutant:
    derivatives = {**problem.derivatives, state: node}

    def function(request: ExecutionRequest) -> FloatArray:
        return solve_ode_dop853(problem, request, derivatives, rtol=1e-10, atol=1e-11)

    equivalent = None
    if _same_expression(problem, problem.derivatives[state], node):
        equivalent = f"d{state}/d{problem.time} is unchanged to 40 digits: {to_text(node)}"
    return ModelMutant(f"{operator}.{label}", operator, text, function, equivalent)


class _TermOperator(MutationOperator):
    """Changes one additive term of one derivative."""

    domains = frozenset({"ode"})

    @abstractmethod
    def change(self, term: Node) -> Node | None: ...

    @abstractmethod
    def describe(self, term: str, state: str) -> str: ...

    def generate(self, problem: ProblemView) -> list[ModelMutant]:
        if not isinstance(problem, OdeSystem):
            return []
        result = []
        for state in problem.states:
            terms = additive_terms(problem.derivatives[state])
            for index, term in enumerate(terms):
                changed = self.change(term)
                kept = [*terms[:index], *([changed] if changed else []), *terms[index + 1 :]]
                text = self.describe(to_text(term), state)
                label = f"d{state}.term{index + 1}"
                result.append(_rhs_mutant(problem, self.id, label, state, join_terms(kept), text))
        return result


class FlipTermSign(_TermOperator):
    id = "flip_term_sign"
    summary = "Reverses the sign of one term of the model."

    def change(self, term: Node) -> Node | None:
        return Neg(term)

    def describe(self, term: str, state: str) -> str:
        return f"the sign of {term} is reversed in the rate of {state}"


class OmitTerm(_TermOperator):
    id = "omit_term"
    summary = "Removes one term of the model."

    def change(self, term: Node) -> Node | None:
        return None

    def describe(self, term: str, state: str) -> str:
        return f"{term} is missing from the rate of {state}"


class ScaleTerm(_TermOperator):
    id = "scale_term"
    summary = "Doubles one term of the model."

    def change(self, term: Node) -> Node | None:
        return Bin("*", Num(2.0), term)

    def describe(self, term: str, state: str) -> str:
        return f"{term} is doubled in the rate of {state}"


class _ParameterOperator(MutationOperator):
    """Changes every use of one parameter in the model."""

    domains = frozenset({"ode"})

    @abstractmethod
    def replacement(self, symbol: str) -> Node: ...

    @abstractmethod
    def describe(self, name: str) -> str: ...

    def generate(self, problem: ProblemView) -> list[ModelMutant]:
        if not isinstance(problem, OdeSystem):
            return []
        result = []
        for name, symbol in problem.parameter_symbols.items():
            for state in problem.states:
                original = problem.derivatives[state]
                if symbol in symbols(original):
                    node = substitute(original, {symbol: self.replacement(symbol)})
                    label = f"{name}.d{state}"
                    result.append(
                        _rhs_mutant(problem, self.id, label, state, node, self.describe(name))
                    )
        return result


class IgnoreParameter(_ParameterOperator):
    id = "ignore_parameter"
    summary = "Treats one parameter as 1."

    def replacement(self, symbol: str) -> Node:
        return Num(1.0)

    def describe(self, name: str) -> str:
        return f"parameter {name} is ignored (used as 1)"


class SquareParameter(_ParameterOperator):
    id = "square_parameter"
    summary = "Applies one parameter twice."

    def replacement(self, symbol: str) -> Node:
        return Pow(Sym(symbol), 2.0)

    def describe(self, name: str) -> str:
        return f"parameter {name} is applied twice"


class InitialStateDefect(MutationOperator):
    id = "initial_state"
    domains = frozenset({"ode"})
    summary = "Ignores or negates one initial value."

    def generate(self, problem: ProblemView) -> list[ModelMutant]:
        if not isinstance(problem, OdeSystem):
            return []
        result = []
        for index, state in enumerate(problem.states):
            for label, factor, text in (
                ("ignored", 0.0, "is ignored (used as 0)"),
                ("negated", -1.0, "has the wrong sign"),
            ):

                def function(
                    request: ExecutionRequest, index: int = index, factor: float = factor
                ) -> FloatArray:
                    start = list(request.initial_state)
                    start[index] *= factor
                    return solve_ode_dop853(
                        problem, request, None, tuple(start), rtol=1e-10, atol=1e-11
                    )

                result.append(
                    ModelMutant(
                        f"{self.id}.{state}.{label}",
                        self.id,
                        f"the initial value of {state} {text}",
                        function,
                    )
                )
        return result


class OutputDefect(MutationOperator):
    """Defects in how a correct solution is returned; they apply to every domain."""

    id = "output_handling"
    domains = frozenset({"ode", "pde"})
    summary = "Returns a correct solution at the wrong time, scale, order or with bad values."

    def generate(self, problem: ProblemView) -> list[ModelMutant]:
        exact = solution(problem)
        time_axis = 0 if isinstance(problem, DiffusionProblem) else 1

        def shifted(values: FloatArray) -> FloatArray:
            moved = np.roll(values, 1, axis=time_axis)
            first = (0, slice(None)) if time_axis == 0 else (slice(None), 0)
            moved[first] = values[first]
            return moved

        def spoiled(values: FloatArray) -> FloatArray:
            changed = values.copy()
            changed[changed.shape[0] // 2, changed.shape[1] // 2] = np.nan
            return changed

        changes: Mapping[str, tuple[str, Callable[[FloatArray], FloatArray]]] = {
            "time_index_shift": ("output lags by one time level", shifted),
            "unit_scale": ("output is 1000 times too large, as after a unit mistake",
                           lambda values: values * 1000.0),
            "non_finite": ("one interior output value is NaN", spoiled),
        }  # fmt: skip
        if len(problem.components) > 1:
            changes = {
                **changes,
                "component_order": ("state components are returned in reverse order",
                                    lambda values: values[::-1]),
            }  # fmt: skip

        def build(label: str, text: str, change: Callable[[FloatArray], FloatArray]) -> ModelMutant:
            def function(request: ExecutionRequest) -> FloatArray:
                return change(exact(request))

            return ModelMutant(f"{self.id}.{label}", self.id, text, function)

        return [build(label, text, change) for label, (text, change) in changes.items()]


class CoarseIntegration(MutationOperator):
    id = "coarse_integration"
    domains = frozenset({"ode"})
    summary = "Integrates with one explicit Euler step per output interval."

    def generate(self, problem: ProblemView) -> list[ModelMutant]:
        if not isinstance(problem, OdeSystem):
            return []

        def euler(request: ExecutionRequest) -> FloatArray:
            times = request.axis("t")
            function = problem.rhs(problem.environment(request))
            values = np.empty(request.shape)
            values[:, 0] = request.initial_state
            with np.errstate(all="ignore"):
                for index in range(1, len(times)):
                    rate = np.asarray(function(times[index - 1], values[:, index - 1]))
                    step = times[index] - times[index - 1]
                    values[:, index] = values[:, index - 1] + step * rate
            if not np.isfinite(values).all():
                raise SolverFailure("explicit Euler overflowed")
            return values

        text = "explicit Euler with one step per output interval"
        return [ModelMutant(f"{self.id}.euler", self.id, text, euler)]


class DiffusionDefect(MutationOperator):
    id = "diffusion_model"
    domains = frozenset({"pde"})
    summary = "Changes the diffusivity, source, initial or boundary data of the PDE."

    def generate(self, problem: ProblemView) -> list[ModelMutant]:
        if not isinstance(problem, DiffusionProblem):
            return []
        spec = problem.problem
        amplitude = Bin("*", Num(0.05), substitute(problem.initial, {
            spec.space: Bin("/", Sym(spec.length), Num(2.0))
        }))  # fmt: skip

        def build(label: str, text: str, **changes: object) -> ModelMutant:
            def function(request: ExecutionRequest) -> FloatArray:
                return solve_diffusion_crank_nicolson(problem, request, **changes)  # type: ignore[arg-type]

            return ModelMutant(f"{self.id}.{label}", self.id, text, function)

        return [
            build("double_diffusivity", "the diffusivity is doubled", diffusivity_factor=2.0),
            build("halve_diffusivity", "the diffusivity is halved", diffusivity_factor=0.5),
            build("omit_source", "the source term is missing", source=Num(0.0)),
            build("flip_source", "the source term has the wrong sign", source=Neg(problem.source)),
            build("scale_source", "the source term is 10% too large",
                  source=Bin("*", Num(1.1), problem.source)),
            build("left_boundary", "the left boundary value is offset by 5% of the peak",
                  left=Bin("+", problem.left, amplitude)),
            build("right_boundary", "the right boundary value is offset by 5% of the peak",
                  right=Bin("+", problem.right, amplitude)),
            build("initial_scale", "the initial profile is 10% too large",
                  initial=Bin("*", Num(1.1), problem.initial)),
        ]  # fmt: skip


_PACKAGED: tuple[MutationOperator, ...] = (
    FlipTermSign(),
    OmitTerm(),
    ScaleTerm(),
    IgnoreParameter(),
    SquareParameter(),
    InitialStateDefect(),
    OutputDefect(),
    CoarseIntegration(),
    DiffusionDefect(),
)
OPERATORS: list[MutationOperator] = list(_PACKAGED)


def register_operator(operator: MutationOperator) -> None:
    """Add a family of defects. An id can be used only once."""
    if operator.id in {item.id for item in OPERATORS}:
        raise PlanError(f"an operator named {operator.id!r} is already registered")
    OPERATORS.append(operator)


def has_added_operators() -> bool:
    return len(OPERATORS) > len(_PACKAGED)


def generate_mutants(problem: ProblemView) -> list[ModelMutant]:
    """Generate all model mutants, interleaved so that a budget still covers every operator."""
    groups = [item.generate(problem) for item in OPERATORS if problem.domain in item.domains]
    longest = max((len(group) for group in groups), default=0)
    return [group[i] for i in range(longest) for group in groups if i < len(group)]
