"""Built-in validators. Each checks one named predicate and states its assumptions."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import cast

import numpy as np

from veriphys.contracts import models as m
from veriphys.contracts.expressions import compile_expression, evaluate, parse_expression
from veriphys.contracts.semantics import REFINEMENT_SAMPLES, validate_contract
from veriphys.problems import CasePoint, DiffusionProblem, OdeSystem, ProblemView, is_inside
from veriphys.problems.solvers import propagate_rk4
from veriphys.runners.protocol import ExecutionRequest, FloatArray
from veriphys.validators.base import CheckContext, Validator
from veriphys.validators.decision import Measurement, compare, decide, norm

BOTH = frozenset({"ode", "pde"})
ODE = frozenset({"ode"})
PDE = frozenset({"pde"})

# Below this relative error a refinement study can no longer see discretisation error.
ROUNDING_FLOOR = 1e-11
WRONG_UNITS = frozenset({"unit.inconsistent", "unit.invalid", "unit.scale"})
# An error this small that ignores refinement says nothing about the order of the method.
INSENSITIVE_ERROR = 1e-6


def _rows(problem: ProblemView, values: FloatArray) -> list[FloatArray]:
    """Split output into components: ODE states are rows, a PDE field is one component."""
    return [values] if isinstance(problem, DiffusionProblem) else list(values)


def _units(problem: ProblemView) -> list[str]:
    return [problem.units[name] for name in problem.components]


class ReferenceAgreement(Validator):
    id = "reference.trajectory"
    version = "1.0.0"
    kind = "reference_agreement"
    domains = BOTH
    summary = "Compares the output with a closed-form or manufactured solution."
    assumptions = ("The oracle solves the problem the contract declares.",)

    def requests(self, context: CheckContext, point: CasePoint) -> list[ExecutionRequest]:
        return [context.problem.request(point)]

    def evaluate(
        self,
        context: CheckContext,
        requests: Sequence[ExecutionRequest],
        outputs: Sequence[FloatArray],
    ) -> Measurement:
        reference = context.reference(requests[0])
        return compare(
            _rows(context.problem, outputs[0] - reference),
            _rows(context.problem, reference),
            context.problem.components,
            _units(context.problem),
            context.limit(),
            "error against the reference",
        )


class DifferentialAgreement(ReferenceAgreement):
    id = "differential.trajectory"
    kind = "differential_agreement"
    summary = "Compares the output with a separate numerical solution of the same equations."
    assumptions = (
        "Agreement does not exclude an error that both routes share, such as a wrong equation.",
    )


class InvariantQuantity(Validator):
    id = "invariant.quantity"
    version = "1.0.0"
    kind = "invariant"
    domains = ODE
    summary = "Checks that a declared quantity is constant or monotone at the sampled times."
    assumptions = ("Behaviour between sample times is not observed.",)

    def requests(self, context: CheckContext, point: CasePoint) -> list[ExecutionRequest]:
        return [context.problem.request(point)]

    def evaluate(
        self,
        context: CheckContext,
        requests: Sequence[ExecutionRequest],
        outputs: Sequence[FloatArray],
    ) -> Measurement:
        predicate = cast(m.Invariant, context.predicate)
        problem = cast(OdeSystem, context.problem)
        env = problem.output_environment(requests[0], outputs[0])
        raw = evaluate(parse_expression(predicate.quantity, set(env)), env)
        quantity = np.array(np.broadcast_to(raw, (requests[0].shape[1],)), dtype=np.float64)
        if predicate.relation == "constant":
            violation = np.abs(quantity - quantity[0])
        elif predicate.relation == "nonincreasing":
            # Rise above the lowest earlier value, so slow drift cannot hide below a step limit.
            violation = quantity - np.minimum.accumulate(quantity)
        else:
            violation = np.maximum.accumulate(quantity) - quantity
        return compare(
            [violation],
            [quantity],
            [predicate.quantity],
            [predicate.unit],
            context.limit(),
            f"violation of '{predicate.relation}'",
        )


class InitialCondition(Validator):
    id = "conditions.initial"
    version = "1.0.0"
    kind = "initial_condition"
    domains = BOTH
    summary = "Compares the first output time level with the declared initial data."

    def requests(self, context: CheckContext, point: CasePoint) -> list[ExecutionRequest]:
        return [context.problem.request(point)]

    def evaluate(
        self,
        context: CheckContext,
        requests: Sequence[ExecutionRequest],
        outputs: Sequence[FloatArray],
    ) -> Measurement:
        problem = context.problem
        if isinstance(problem, DiffusionProblem):
            expected = [problem.evaluate_field(problem.initial, requests[0])[0]]
            actual = [outputs[0][0]]
        else:
            expected = [np.array([value]) for value in requests[0].initial_state]
            actual = [row[:1] for row in outputs[0]]
        return compare(
            [a - b for a, b in zip(actual, expected, strict=True)],
            expected,
            problem.components,
            _units(problem),
            context.limit(),
            "error at the initial time",
        )


class BoundaryCondition(Validator):
    id = "conditions.boundary"
    version = "1.0.0"
    kind = "boundary_condition"
    domains = PDE
    summary = "Compares both end nodes with the declared Dirichlet data at every time level."

    def requests(self, context: CheckContext, point: CasePoint) -> list[ExecutionRequest]:
        return [context.problem.request(point)]

    def evaluate(
        self,
        context: CheckContext,
        requests: Sequence[ExecutionRequest],
        outputs: Sequence[FloatArray],
    ) -> Measurement:
        problem = cast(DiffusionProblem, context.problem)
        left = problem.evaluate_field(problem.left, requests[0])[:, 0]
        right = problem.evaluate_field(problem.right, requests[0])[:, -1]
        unit = problem.units[problem.problem.field]
        result = compare(
            [outputs[0][:, 0] - left, outputs[0][:, -1] - right],
            [left, right],
            ["left boundary", "right boundary"],
            [unit, unit],
            context.limit(),
            "boundary error",
        )
        # Homogeneous data is still informative: a wrong boundary value is visible against zero.
        return Measurement(
            result.status, result.observed, result.allowed, result.summary, True, result.details
        )


class FlowDefect(Validator):
    id = "residual.flow_defect"
    version = "1.0.0"
    kind = "residual_bound"
    domains = ODE
    summary = (
        "Propagates each output state over one sample interval with the declared equations and "
        "compares it with the next output state."
    )
    assumptions = (
        "The trusted RK4 propagation is refined until it is ten times finer than the limit.",
    )

    def requests(self, context: CheckContext, point: CasePoint) -> list[ExecutionRequest]:
        return [context.problem.request(point)]

    def evaluate(
        self,
        context: CheckContext,
        requests: Sequence[ExecutionRequest],
        outputs: Sequence[FloatArray],
    ) -> Measurement:
        problem = cast(OdeSystem, context.problem)
        tolerance = context.limit()
        values = outputs[0]
        times = np.asarray(requests[0].axis("t"))
        function = problem.rhs(problem.environment(requests[0]))
        limits = np.array(
            [tolerance.absolute + tolerance.relative * norm(row, tolerance.norm) for row in values]
        )
        step = float(times[1] - times[0])
        coarse = propagate_rk4(function, times[:-1], values[:, :-1], step, 8)
        for substeps in (16, 32, 64, 128, 256):
            fine = propagate_rk4(function, times[:-1], values[:, :-1], step, substeps)
            with np.errstate(invalid="ignore"):
                uncertainty = np.max(np.abs(fine - coarse), axis=1)
            coarse = fine
            if bool(np.all(uncertainty <= 0.1 * limits)):
                break
        else:
            return Measurement(
                "INCONCLUSIVE", None, None, "the trusted propagation did not reach its accuracy"
            )
        return compare(
            list(values[:, 1:] - coarse),
            list(values),
            problem.components,
            _units(problem),
            tolerance,
            "one-interval defect",
        )


class DiffusionResidual(Validator):
    id = "residual.diffusion_midpoint"
    version = "1.0.0"
    kind = "residual_bound"
    domains = PDE
    summary = "Evaluates the declared equation at time midpoints with second-order differences."
    assumptions = ("The tolerance covers the truncation error of the residual stencil.",)

    def requests(self, context: CheckContext, point: CasePoint) -> list[ExecutionRequest]:
        return [context.problem.request(point)]

    def evaluate(
        self,
        context: CheckContext,
        requests: Sequence[ExecutionRequest],
        outputs: Sequence[FloatArray],
    ) -> Measurement:
        problem = cast(DiffusionProblem, context.problem)
        u = outputs[0]
        x, t = np.asarray(requests[0].axis("x")), np.asarray(requests[0].axis("t"))
        diffusivity = problem.environment(requests[0])[problem.problem.diffusivity]
        rate = np.diff(u, axis=0)[:, 1:-1] / (t[1] - t[0])
        curvature = (u[:, 2:] - 2 * u[:, 1:-1] + u[:, :-2]) / (x[1] - x[0]) ** 2
        flux = diffusivity * 0.5 * (curvature[1:] + curvature[:-1])
        source = problem.evaluate_field(problem.source, requests[0])[:, 1:-1]
        forcing = 0.5 * (source[1:] + source[:-1])
        units = problem.units
        return compare(
            [rate - flux - forcing],
            [np.abs(rate) + np.abs(flux) + np.abs(forcing)],
            [problem.problem.field],
            [f"({units[problem.problem.field]})/({units[problem.problem.time]})"],
            context.limit(),
            "equation residual",
        )


class ConvergenceOrder(Validator):
    id = "convergence.refinement"
    version = "1.0.0"
    kind = "convergence_order"
    domains = BOTH
    summary = "Fits the observed order of accuracy over a declared refinement sequence."
    assumptions = (
        "The refinement sequence is in the asymptotic range.",
        "The candidate honours the declared step-size key (ODE) or the supplied mesh (PDE).",
    )
    point_set = "nominal"
    searchable = False

    def requests(self, context: CheckContext, point: CasePoint) -> list[ExecutionRequest]:
        predicate = cast(m.ConvergenceOrder, context.predicate)
        if isinstance(context.problem, DiffusionProblem):
            return [
                context.problem.request(point, resolution=int(level)) for level in predicate.levels
            ]
        return [
            context.problem.request(
                point, config={str(predicate.step_key): level}, resolution=REFINEMENT_SAMPLES
            )
            for level in predicate.levels
        ]

    def evaluate(
        self,
        context: CheckContext,
        requests: Sequence[ExecutionRequest],
        outputs: Sequence[FloatArray],
    ) -> Measurement:
        predicate = cast(m.ConvergenceOrder, context.predicate)
        errors = []
        for request, output in zip(requests, outputs, strict=True):
            reference = context.reference(request)
            relative = [
                norm(a - b, "max") / max(norm(b, "max"), np.finfo(float).tiny)
                for a, b in zip(
                    _rows(context.problem, output), _rows(context.problem, reference), strict=True
                )
            ]
            errors.append(max(relative))
        if isinstance(context.problem, DiffusionProblem):
            steps = [1.0 / (level - 1) for level in predicate.levels]
        else:
            steps = list(predicate.levels)
        details: dict[str, object] = {
            "levels": list(predicate.levels),
            "relative_steps": steps,
            "relative_max_errors": errors,
            "expected_order": predicate.expected,
            "method": "least-squares slope of log(error) against log(step)",
        }
        if min(errors) <= ROUNDING_FLOOR:
            return Measurement(
                "INCONCLUSIVE", None, None,
                "errors reach the rounding floor, so no order can be measured", True, details,
            )  # fmt: skip
        if max(errors) < INSENSITIVE_ERROR and errors[0] < 2 * errors[-1]:
            return Measurement(
                "INCONCLUSIVE", None, None,
                "the error is small and does not respond to refinement", True, details,
            )  # fmt: skip
        logs = np.log(np.asarray(steps)), np.log(np.asarray(errors))
        order = float(np.polyfit(logs[0], logs[1], 1)[0])
        details["observed_order"] = order
        details["pairwise_orders"] = [
            float(math.log(errors[i] / errors[i + 1]) / math.log(steps[i] / steps[i + 1]))
            for i in range(len(errors) - 1)
        ]
        text = f"observed order {order:.3f}, declared range [{predicate.minimum}, "
        text += f"{predicate.maximum}]"
        # Reported as a shortfall, so that "observed <= allowed" keeps its usual meaning.
        shortfall = max(0.0, predicate.expected - order)
        allowed = predicate.expected - predicate.minimum
        if order > predicate.maximum:
            text += "; a higher order than declared suggests error cancellation"
            return Measurement("INCONCLUSIVE", shortfall, allowed, text, True, details)
        met = order >= predicate.minimum
        return Measurement("PASS" if met else "FAIL", shortfall, allowed, text, True, details)


class MetamorphicTransform(Validator):
    id = "metamorphic.transform"
    version = "1.0.0"
    kind = "metamorphic_relation"
    domains = ODE
    summary = "Transforms the inputs and checks that the output transforms as declared."
    assumptions = ("Both runs lie inside the declared operating domain.",)

    def _transformed(self, context: CheckContext, point: CasePoint) -> CasePoint:
        predicate = cast(m.MetamorphicRelation, context.predicate)
        problem = cast(OdeSystem, context.problem)
        env = {**problem.environment(problem.request(point)), **predicate.constants}
        parameters, initial = dict(point.parameters), dict(point.initial)
        for name, text in predicate.parameters.items():
            parameters[name] = float(evaluate(parse_expression(text, set(env)), env))
        for state, text in predicate.initial_conditions.items():
            initial[state] = float(evaluate(parse_expression(text, set(env)), env))
        return CasePoint(parameters, initial)

    def applicable(self, context: CheckContext, point: CasePoint) -> bool:
        return super().applicable(context, point) and is_inside(
            self._transformed(context, point), context.problem.axes
        )

    def requests(self, context: CheckContext, point: CasePoint) -> list[ExecutionRequest]:
        problem = context.problem
        return [problem.request(point), problem.request(self._transformed(context, point))]

    def evaluate(
        self,
        context: CheckContext,
        requests: Sequence[ExecutionRequest],
        outputs: Sequence[FloatArray],
    ) -> Measurement:
        predicate = cast(m.MetamorphicRelation, context.predicate)
        problem = cast(OdeSystem, context.problem)
        env = {**problem.output_environment(requests[0], outputs[0]), **predicate.constants}
        expected = [
            np.array(
                np.broadcast_to(
                    evaluate(parse_expression(predicate.expected[state], set(env)), env),
                    outputs[1][index].shape,
                )
            )
            for index, state in enumerate(problem.states)
        ]
        return compare(
            [outputs[1][index] - row for index, row in enumerate(expected)],
            expected,
            problem.components,
            _units(problem),
            context.limit(),
            "violation of the declared relation",
        )


class StateBounds(Validator):
    id = "stability.bounds"
    version = "1.0.0"
    kind = "stability_or_domain"
    domains = BOTH
    summary = "Checks that state magnitudes stay below declared bounds."

    def requests(self, context: CheckContext, point: CasePoint) -> list[ExecutionRequest]:
        return [context.problem.request(point)]

    def evaluate(
        self,
        context: CheckContext,
        requests: Sequence[ExecutionRequest],
        outputs: Sequence[FloatArray],
    ) -> Measurement:
        predicate = cast(m.StabilityOrDomain, context.predicate)
        problem = context.problem
        excess, bounds, names, units = [], [], [], []
        for index, state in enumerate(problem.components):
            if state not in predicate.bounds:
                continue
            values = _rows(problem, outputs[0])[index]
            if isinstance(problem, DiffusionProblem):
                bound = problem.evaluate_field(
                    parse_expression(predicate.bounds[state]), requests[0]
                )
            else:
                env = problem.environment(requests[0])
                env[problem.time] = np.asarray(requests[0].axis("t"))
                with np.errstate(all="ignore"):
                    raw = compile_expression(parse_expression(predicate.bounds[state]))(env)
                bound = np.array(np.broadcast_to(raw, values.shape), dtype=np.float64)
            excess.append(np.maximum(np.abs(values) - bound, 0.0))
            bounds.append(bound)
            names.append(state)
            units.append(problem.units[state])
        return compare(excess, bounds, names, units, context.limit(), "excess over the bound")


class ParameterSensitivity(Validator):
    id = "sensitivity.input_response"
    version = "1.0.0"
    kind = "parameter_sensitivity"
    domains = BOTH
    summary = "Perturbs each input in turn and compares the response with the oracle's response."
    assumptions = ("Inputs are perturbed one at a time; interactions are not examined.",)
    point_set = "few"
    searchable = False

    def _points(self, context: CheckContext, point: CasePoint) -> list[CasePoint]:
        predicate = cast(m.ParameterSensitivity, context.predicate)
        points = [point]
        for axis in context.problem.axes:
            if axis.width == 0:
                continue
            value = point.value(axis)
            step = predicate.relative_step * (abs(value) or axis.width)
            moved = next((v for v in (value + step, value - step) if axis.contains(v)), None)
            if moved is not None:
                points.append(point.replace(axis, moved))
        return points

    def requests(self, context: CheckContext, point: CasePoint) -> list[ExecutionRequest]:
        return [context.problem.request(item) for item in self._points(context, point)]

    def evaluate(
        self,
        context: CheckContext,
        requests: Sequence[ExecutionRequest],
        outputs: Sequence[FloatArray],
    ) -> Measurement:
        problem = context.problem
        if isinstance(problem, DiffusionProblem):
            # Perturbing mesh-controlling inputs changes the mesh, so compare final profiles.
            outputs = [item[-1:, :] for item in outputs]
            references = [context.reference(request)[-1:, :] for request in requests]
        else:
            references = [context.reference(request) for request in requests]
        errors, scales, names, units = [], [], [], []
        base_rows = _rows(problem, references[0])
        for index in range(1, len(requests)):
            gap = (outputs[index] - outputs[0]) - (references[index] - references[0])
            for row, base, name, unit in zip(
                _rows(problem, gap), base_rows, problem.components, _units(problem), strict=True
            ):
                errors.append(row)
                scales.append(base)
                names.append(f"{name} (perturbed input {index})")
                units.append(unit)
        if not errors:
            return Measurement("INCONCLUSIVE", None, None, "no input can be perturbed", False)
        return compare(errors, scales, names, units, context.limit(), "error of the response")


class DimensionalConsistency(Validator):
    id = "dimensional.contract"
    version = "1.0.0"
    kind = "dimensional_consistency"
    domains = BOTH
    summary = "Checks the dimensions of the contract's equations, oracles and predicates."
    assumptions = ("This examines the contract, not the candidate's source code.",)
    point_set = "nominal"
    searchable = False

    def requests(self, context: CheckContext, point: CasePoint) -> list[ExecutionRequest]:
        return []

    def evaluate(
        self,
        context: CheckContext,
        requests: Sequence[ExecutionRequest],
        outputs: Sequence[FloatArray],
    ) -> Measurement:
        findings = validate_contract(context.problem.contract)
        wrong = [item for item in findings if item.code in WRONG_UNITS]
        unknown = [item for item in findings if item.code == "unit.unknown"]
        details = {"findings": [str(item) for item in (*wrong, *unknown)]}
        if wrong:
            text = f"{len(wrong)} dimensional inconsistencies"
            return Measurement("FAIL", float(len(wrong)), 0.0, text, True, details)
        if unknown:
            text = "unknown units prevent a conclusion"
            return Measurement("INCONCLUSIVE", None, None, text, True, details)
        text = "all declared expressions are dimensionally consistent"
        return Measurement("PASS", 0.0, 0.0, text, True, details)


class Repeatability(Validator):
    id = "interface.repeatability"
    version = "1.0.0"
    kind = "repeatability"
    domains = BOTH
    summary = "Runs the same request twice and requires bit-identical output."
    assumptions = ("Both runs use the same machine, image and thread count.",)
    point_set = "nominal"
    searchable = False

    def requests(self, context: CheckContext, point: CasePoint) -> list[ExecutionRequest]:
        problem = context.problem
        return [problem.request(point), problem.request(point, replicate=1)]

    def evaluate(
        self,
        context: CheckContext,
        requests: Sequence[ExecutionRequest],
        outputs: Sequence[FloatArray],
    ) -> Measurement:
        largest = norm(outputs[0] - outputs[1], "max")
        return Measurement(
            decide(largest, 0.0), largest, 0.0, f"largest difference between runs: {largest:.3g}"
        )
