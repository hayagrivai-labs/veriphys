"""Semantic validation: is a well-formed contract also meaningful?

Structure is checked by the models. This module checks links, domains, units, tolerances and
oracle assertions. Any ``error`` blocks plan freezing.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from itertools import pairwise

from veriphys.contracts import models as m
from veriphys.contracts.diagnostics import Diagnostic, Severity
from veriphys.contracts.expressions import (
    RESERVED_NAMES,
    Node,
    Sym,
    parse_expression,
    symbols,
)
from veriphys.contracts.units import (
    UNKNOWN,
    conversion_factor,
    dimensions_of,
    infer_dimensions,
    parse_unit,
    require_same,
)
from veriphys.errors import ContractError, ExpressionError, UnitError, UnitScaleError
from veriphys.oracles.graph import OracleGraph
from veriphys.oracles.registry import BUILTINS
from veriphys.problems.pde import MAX_TIME_STEPS, time_steps
from veriphys.problems.points import satisfies

# Predicates whose verdict depends on a numeric tolerance.
NEEDS_TOLERANCE = frozenset(
    {
        "reference_agreement",
        "differential_agreement",
        "invariant",
        "initial_condition",
        "boundary_condition",
        "residual_bound",
        "metamorphic_relation",
        "stability_or_domain",
        "parameter_sensitivity",
    }
)
# Number of equally spaced output times in a step refinement study.
REFINEMENT_SAMPLES = 11


class _Checker:
    def __init__(self, contract: m.Contract) -> None:
        self.contract = contract
        self.problem = contract.problem
        self.found: list[Diagnostic] = []
        self.states = [v.symbol for v in self.problem.variables if v.role == "state"]
        self.independent = [v.symbol for v in self.problem.variables if v.role == "independent"]
        self.units = {v.symbol: v.unit for v in self.problem.variables}
        self.units.update({p.symbol: p.unit for p in self.problem.parameters})
        if isinstance(self.problem, m.OdeProblem):
            for item in self.problem.initial_conditions:
                self.units.setdefault(item.symbol, self.units.get(item.state, UNKNOWN))

    def add(self, severity: Severity, code: str, path: str, message: str) -> None:
        self.found.append(Diagnostic(severity, code, path, message))

    def error(self, code: str, path: str, message: str) -> None:
        self.add("error", code, path, message)

    def unique(self, values: Iterable[str], path: str, what: str) -> None:
        seen: set[str] = set()
        for value in values:
            if value in seen:
                self.error("link.duplicate", path, f"duplicate {what} {value!r}")
            seen.add(value)

    def expression(
        self, text: str, allowed: Iterable[str], path: str, unit: str | None = None
    ) -> Node | None:
        """Parse an expression and, when ``unit`` is given, compare its dimension."""
        try:
            node = parse_expression(text, set(allowed))
        except ExpressionError as exc:
            self.error("expression.invalid", path, str(exc))
            return None
        if unit is not None:
            self.dimension(node, unit, path)
        return node

    def dimension(self, node: Node, unit: str, path: str) -> None:
        try:
            expected = dimensions_of(unit)
            actual = infer_dimensions(node, self.units)
            if expected is None or actual is None:
                text = "an unknown unit prevents a dimension check"
                self.add("warning", "unit.unknown", path, text)
            else:
                require_same(actual, expected, f"the expression does not have the unit {unit}")
        except UnitScaleError as exc:
            self.error("unit.scale", path, str(exc))
        except UnitError as exc:
            self.error("unit.inconsistent", path, str(exc))

    # -- sections ---------------------------------------------------------------------------

    def symbols(self) -> None:
        names = [v.symbol for v in self.problem.variables]
        names += [p.symbol for p in self.problem.parameters]
        if isinstance(self.problem, m.OdeProblem):
            names += [i.symbol for i in self.problem.initial_conditions]
        self.unique(names, "$.problem", "symbol")
        self.unique([p.name for p in self.problem.parameters], "$.problem.parameters", "parameter")
        self.unique([a.id for a in self.problem.assumptions], "$.problem.assumptions", "assumption")
        self.unique([e.id for e in self.problem.equations], "$.problem.equations", "equation")
        for name in names:
            if name in RESERVED_NAMES:
                self.error("symbol.reserved", "$.problem", f"symbol {name!r} is reserved")
        for owner, unit in self.units.items():
            if unit == UNKNOWN:
                self.add("warning", "unit.unknown", "$.problem", f"the unit of {owner} is unknown")
                continue
            try:
                parse_unit(unit)
            except UnitError as exc:
                self.error("unit.invalid", "$.problem", f"{owner}: {exc}")

    def interval(self, limits: m.Range, nominal: float, bounds: m.Bounds, path: str) -> None:
        if limits.min > limits.max:
            self.error("domain.empty", path, "range.min is greater than range.max")
            return
        if not limits.min <= nominal <= limits.max:
            self.error("domain.nominal", path, f"nominal {nominal!r} is outside the declared range")
        for value in (limits.min, limits.max, nominal):
            if not satisfies(value, bounds):
                self.error("domain.constraint", path, f"{value!r} violates the declared constraint")

    def parameters(self) -> None:
        for item in self.problem.parameters:
            path = f"$.problem.parameters.{item.name}"
            self.interval(item.range, item.nominal, item.constraint, path)
            if item.nominal in (0.0, 1.0) and item.range.min < item.range.max:
                self.add(
                    "info",
                    "domain.uninformative_nominal",
                    path,
                    f"nominal value {item.nominal:g} can hide misuse of this parameter; "
                    "the planner also samples other values",
                )

    def ode(self, problem: m.OdeProblem) -> None:
        if len(self.independent) != 1:
            self.error("variable.independent", "$.problem.variables", "an ODE has one independent")
            return
        time = self.independent[0]
        if set(problem.derivatives) != set(self.states):
            self.error(
                "variable.derivatives",
                "$.problem.derivatives",
                "derivatives must be given for exactly the state variables",
            )
        states = [item.state for item in problem.initial_conditions]
        if sorted(states) != sorted(self.states):
            self.error(
                "variable.initial",
                "$.problem.initial_conditions",
                "initial conditions must be given for exactly the state variables",
            )
        for item in problem.initial_conditions:
            path = f"$.problem.initial_conditions.{item.state}"
            self.interval(item.range, item.nominal, m.Bounds(), path)
        self.time_grid(problem.grid)
        allowed = [time, *self.states, *(p.symbol for p in problem.parameters)]
        for state, text in problem.derivatives.items():
            path = f"$.problem.derivatives.{state}"
            node = self.expression(text, allowed, path)
            if node is not None and state in self.units:
                self.rate_dimension(node, state, time, path)

    def time_grid(self, grid: m.OdeGrid) -> None:
        path = "$.problem.grid"
        if grid.stop <= grid.start:
            self.error("domain.empty", path, "grid.stop must be after grid.start")
            return
        step = (grid.stop - grid.start) / (grid.samples - 1)
        times = [grid.start + step * index for index in range(grid.samples)]
        if any(abs(b - a - step) > 1e-6 * step for a, b in pairwise(times)):
            text = "the sample times cannot be told apart in 64-bit arithmetic; start nearer to 0"
            self.error("domain.resolution", path, text)

    def rate_dimension(self, node: Node, state: str, time: str, path: str) -> None:
        if UNKNOWN in (self.units[state], self.units[time]):
            self.add("warning", "unit.unknown", path, "an unknown unit prevents a dimension check")
            return
        self.dimension(node, f"({self.units[state]})/({self.units[time]})", path)

    def pde(self, problem: m.PdeProblem) -> None:
        if sorted(self.independent) != sorted([problem.space, problem.time]):
            self.error(
                "variable.independent",
                "$.problem.variables",
                "space and time must be exactly the independent variables",
            )
            return
        if self.states != [problem.field]:
            self.error("variable.state", "$.problem.variables", "field must be the only state")
            return
        parameters = {p.symbol: p for p in problem.parameters}
        for role in ("diffusivity", "length"):
            symbol = getattr(problem, role)
            if symbol not in parameters:
                self.error("variable.role", f"$.problem.{role}", f"{symbol!r} is not a parameter")
            elif parameters[symbol].range.min <= 0:
                self.error("domain.constraint", f"$.problem.{role}", f"{role} must be positive")
        if any(item.severity == "error" for item in self.found):
            return
        self.mesh(problem, parameters[problem.length], parameters[problem.diffusivity])
        field_unit, time_unit = self.units[problem.field], self.units[problem.time]
        if UNKNOWN not in (field_unit, time_unit):
            rate = f"({field_unit})/({time_unit})"
            space_unit = self.units[problem.space]
            if space_unit != UNKNOWN and problem.diffusivity in parameters:
                self.expression(
                    problem.diffusivity,
                    parameters,
                    "$.problem.diffusivity",
                    f"({space_unit})*({space_unit})/({time_unit})",
                )
        else:
            rate = None
        space, time = problem.space, problem.time
        self.expression(problem.source, {space, time, *parameters}, "$.problem.source", rate)
        self.expression(problem.initial, {space, *parameters}, "$.problem.initial", field_unit)
        for side in ("boundary_left", "boundary_right"):
            self.expression(
                getattr(problem, side), {time, *parameters}, f"$.problem.{side}", field_unit
            )

    def mesh(self, problem: m.PdeProblem, length: m.Parameter, diffusivity: m.Parameter) -> None:
        """The number of time steps must stay affordable wherever the search may go."""
        needed = {
            "$.problem.grid": time_steps(
                problem.grid, problem.grid.nodes, length.range.min, diffusivity.range.max
            )
        }
        for claim in self.contract.claims:
            if isinstance(claim.predicate, m.ConvergenceOrder):
                finest = max(2, int(max(claim.predicate.levels)))
                needed[f"$.claims.{claim.id}.predicate"] = time_steps(
                    problem.grid, finest, length.nominal, diffusivity.nominal
                )
        for path, steps in needed.items():
            if steps > MAX_TIME_STEPS:
                text = f"the mesh needs up to {steps} time steps; the limit is {MAX_TIME_STEPS}"
                self.error("domain.resolution", path, text)

    def oracles(self) -> None:
        self.unique([o.id for o in self.contract.oracles], "$.oracles", "oracle")
        for oracle in self.contract.oracles:
            path = f"$.oracles.{oracle.id}"
            if isinstance(oracle.implementation, m.BuiltinOracle):
                self.builtin(oracle, oracle.implementation.name, path)
            else:
                self.expression_oracle(oracle.implementation.expressions, path)
            if oracle.provenance.review.status == "NOT_REVIEWED":
                self.add("info", "review.oracle", path, "oracle provenance is not reviewed")
        try:
            graph = OracleGraph(self.contract.oracles)
        except ContractError as exc:
            self.error("oracle.graph", "$.oracles", str(exc))
            return
        for index, item in enumerate(self.contract.oracle_relationships):
            path = f"$.oracle_relationships.{index}"
            first, second = item.between
            if first not in graph.oracles or second not in graph.oracles or first == second:
                self.error("link.oracle", path, "relationship must name two declared oracles")
                continue
            actual = graph.assess(first, second)
            if item.asserted != actual.relationship:
                self.error(
                    "oracle.false_relationship",
                    path,
                    f"{first} and {second} are asserted {item.asserted}, but recorded provenance "
                    f"gives {actual.relationship}: {'; '.join(actual.reasons)}",
                )

    def builtin(self, oracle: m.Oracle, name: str, path: str) -> None:
        builtin = BUILTINS.get(name)
        if builtin is None:
            self.error("oracle.unknown", path, f"no built-in oracle named {name!r}")
            return
        if builtin.domain != self.problem.domain:
            self.error("oracle.domain", path, f"{name} supports {builtin.domain} problems only")
        if oracle.kind != builtin.kind:
            self.error("oracle.kind", path, f"{name} is {builtin.kind}, not {oracle.kind}")
        declared = {p.name: p for p in self.problem.parameters}
        missing = set(builtin.parameters) - set(declared)
        if missing:
            self.error("oracle.parameters", path, f"{name} needs parameters {sorted(missing)}")
        for key, bounds in builtin.parameters.items():
            limits = declared[key].range if key in declared else None
            if limits and not (satisfies(limits.min, bounds) and satisfies(limits.max, bounds)):
                text = f"{name} is not defined on the whole declared range of {key}"
                self.error("oracle.domain", path, text)
        if builtin.states and list(builtin.states) != self.states:
            self.error("oracle.states", path, f"{name} needs states {list(builtin.states)}")

    def expression_oracle(self, expressions: Mapping[str, str], path: str) -> None:
        if set(expressions) != set(self.states):
            self.error("oracle.states", path, "an expression oracle must cover every state")
        for state, text in expressions.items():
            self.expression(text, self.solution_symbols(), f"{path}.{state}", self.units.get(state))

    def solution_symbols(self) -> set[str]:
        """Symbols known without running anything: coordinates, parameters, initial values."""
        return set(self.units) - set(self.states)

    def claims(self) -> None:
        self.unique([c.id for c in self.contract.claims], "$.claims", "claim")
        assumptions = {a.id for a in self.problem.assumptions}
        parameters = {p.name: p for p in self.problem.parameters}
        for claim in self.contract.claims:
            path = f"$.claims.{claim.id}"
            for name in claim.applicability.assumptions:
                if name not in assumptions:
                    self.error("link.assumption", path, f"unknown assumption {name!r}")
            for condition in claim.applicability.conditions:
                if condition.parameter not in parameters:
                    self.error("link.parameter", path, f"unknown parameter {condition.parameter!r}")
            self.predicate(claim.predicate, f"{path}.predicate")

    def predicate(self, predicate: m.Predicate, path: str) -> None:
        ode = isinstance(self.problem, m.OdeProblem)
        handlers: dict[str, Callable[[], None]] = {}
        if isinstance(
            predicate,
            m.ReferenceAgreement
            | m.DifferentialAgreement
            | m.ConvergenceOrder
            | m.ParameterSensitivity,
        ):
            self.oracle_link(predicate, path)
        if isinstance(predicate, m.Invariant):
            handlers["ode"] = lambda: self.invariant(predicate, path)
        elif isinstance(predicate, m.MetamorphicRelation):
            handlers["ode"] = lambda: self.metamorphic(predicate, path)
        elif isinstance(predicate, m.BoundaryCondition):
            handlers["pde"] = lambda: None
        elif isinstance(predicate, m.StabilityOrDomain):
            self.state_expressions(predicate.bounds, self.solution_symbols(), path, partial=True)
        elif isinstance(predicate, m.ConvergenceOrder):
            self.convergence(predicate, path, ode=ode)
        if handlers and self.problem.domain not in handlers:
            self.error(
                "claim.unsupported",
                path,
                f"{predicate.kind} is not supported for {self.problem.domain} problems",
            )
        elif handlers:
            handlers[self.problem.domain]()

    def oracle_link(
        self,
        predicate: m.ReferenceAgreement
        | m.DifferentialAgreement
        | m.ConvergenceOrder
        | m.ParameterSensitivity,
        path: str,
    ) -> None:
        oracle = next((o for o in self.contract.oracles if o.id == predicate.oracle), None)
        if oracle is None:
            self.error("link.oracle", path, f"unknown oracle {predicate.oracle!r}")
        elif (predicate.kind == "differential_agreement") and oracle.kind != "numerical":
            self.error("oracle.kind", path, "differential agreement needs a numerical oracle")
        elif (predicate.kind == "reference_agreement") and oracle.kind == "numerical":
            self.error(
                "oracle.kind",
                path,
                "a numerical solver is not a reference solution; use differential_agreement",
            )

    def invariant(self, predicate: m.Invariant, path: str) -> None:
        node = self.expression(predicate.quantity, self.units, path, predicate.unit)
        if node is not None and not symbols(node) & set(self.states):
            self.error("claim.vacuous", path, "the quantity does not depend on any state variable")

    def metamorphic(self, predicate: m.MetamorphicRelation, path: str) -> None:
        problem = self.problem
        assert isinstance(problem, m.OdeProblem)
        constants = set(predicate.constants)
        clash = constants & (set(self.units) | RESERVED_NAMES)
        if clash:
            self.error("symbol.reserved", path, f"constants {sorted(clash)} are already defined")
            return
        for name in predicate.constants:
            self.units[name] = "1"
        parameters = {p.name: p for p in problem.parameters}
        initial = {i.state: i for i in problem.initial_conditions}
        inputs = self.solution_symbols() - set(self.independent)
        changes = False
        for name, text in predicate.parameters.items():
            if name not in parameters:
                self.error("link.parameter", path, f"unknown parameter {name!r}")
            else:
                target = parameters[name]
                where = f"{path}.parameters.{name}"
                changes |= self.expression(text, inputs, where, target.unit) != Sym(target.symbol)
        for state, text in predicate.initial_conditions.items():
            if state not in initial:
                self.error("link.state", path, f"unknown state {state!r}")
            else:
                where = f"{path}.initial_conditions.{state}"
                node = self.expression(text, inputs, where, self.units[state])
                changes |= node != Sym(initial[state].symbol)
        self.state_expressions(predicate.expected, {*self.states, *inputs}, f"{path}.expected")
        if not changes:
            self.error("claim.vacuous", path, "the relation transforms nothing")
        if all(value == 1.0 for value in predicate.constants.values()):
            self.error("claim.vacuous", path, "every constant is 1, so the relation is trivial")
        for name in predicate.constants:
            del self.units[name]

    def state_expressions(
        self, expressions: Mapping[str, str], allowed: set[str], path: str, *, partial: bool = False
    ) -> None:
        unknown = set(expressions) - set(self.states)
        if unknown or (not partial and set(expressions) != set(self.states)):
            self.error("link.state", path, "expressions must be keyed by the state variables")
            return
        for state, text in expressions.items():
            self.expression(text, allowed, f"{path}.{state}", self.units[state])

    def convergence(self, predicate: m.ConvergenceOrder, path: str, *, ode: bool) -> None:
        if not predicate.minimum <= predicate.expected <= predicate.maximum:
            self.error("claim.order", path, "expected order must lie between minimum and maximum")
        if predicate.minimum <= 0:
            self.error("claim.vacuous", path, "a non-positive minimum order is always satisfied")
        levels = predicate.levels
        if ode:
            if predicate.step_key is None:
                self.error("claim.step_key", path, "ODE refinement needs step_key")
            if any(b >= a for a, b in pairwise(levels)) or levels[-1] <= 0:
                self.error("claim.levels", path, "step sizes must be positive and decreasing")
            elif isinstance(self.problem, m.OdeProblem):
                # A fixed-step program that ends a step at each output time would use other steps.
                grid = self.problem.grid
                interval = (grid.stop - grid.start) / (REFINEMENT_SAMPLES - 1)
                ratios = [interval / level for level in levels]
                if any(abs(ratio - round(ratio)) > 1e-6 * ratio for ratio in ratios):
                    self.add(
                        "warning",
                        "claim.levels_uneven",
                        path,
                        f"step sizes should divide the output interval of the study, {interval:g}; "
                        "otherwise a correct program can show a wrong order",
                    )
        else:
            if predicate.step_key is not None:
                self.error("claim.step_key", path, "mesh refinement does not use step_key")
            if any(level != int(level) or not 5 <= level <= 401 for level in levels):
                self.error("claim.levels", path, "node counts must be integers from 5 to 401")
            elif any(b <= a for a, b in pairwise(levels)):
                self.error("claim.levels", path, "node counts must increase")

    def verification(self) -> None:
        policy = self.contract.verification
        for name, tolerance in policy.tolerances.items():
            path = f"$.verification.tolerances.{name}"
            if tolerance.absolute == 0 and tolerance.relative == 0:
                self.error("tolerance.zero", path, "a zero tolerance rejects every computation")
            if tolerance.relative >= 1:
                self.error(
                    "tolerance.vacuous", path, "a relative tolerance of 1 or more is vacuous"
                )
            elif tolerance.relative >= 0.1:
                self.add("warning", "tolerance.loose", path, "relative tolerance of 10% or more")
        claims = {c.id: c for c in self.contract.claims}
        self.unique([o.id for o in self.contract.obligations], "$.obligations", "obligation")
        for item in self.contract.obligations:
            path = f"$.obligations.{item.id}"
            if item.claim_id not in claims:
                self.error("link.claim", path, f"unknown claim {item.claim_id!r}")
            elif item.required != claims[item.claim_id].required:
                self.error(
                    "claim.weakened",
                    path,
                    "an obligation is required exactly when its claim is; state optional "
                    "evidence as an optional claim of its own",
                )
            if item.tolerance is not None and item.tolerance not in policy.tolerances:
                self.error("link.tolerance", path, f"unknown tolerance {item.tolerance!r}")
        for claim in self.contract.claims:
            explicit = [o for o in self.contract.obligations if o.claim_id == claim.id]
            path = f"$.claims.{claim.id}"
            if claim.predicate.kind in NEEDS_TOLERANCE:
                names: list[str | None] = [o.tolerance for o in explicit] or [None]
                for given in names:
                    if given is None and claim.id not in policy.tolerances:
                        self.error(
                            "tolerance.missing",
                            path,
                            f"no tolerance is given; add verification.tolerances.{claim.id} "
                            "or name one in an explicit obligation",
                        )
        if not any(c.required for c in self.contract.claims):
            self.error("claim.none_required", "$.claims", "at least one claim must be required")
        elif all(
            c.predicate.kind == "dimensional_consistency"
            for c in self.contract.claims
            if c.required
        ):
            text = "no required claim depends on the candidate's output"
            self.error("claim.vacuous", "$.claims", text)
        self.explicit_cases()

    def explicit_cases(self) -> None:
        limits = {("parameters", p.name): (p.range, p.constraint) for p in self.problem.parameters}
        if isinstance(self.problem, m.OdeProblem):
            for item in self.problem.initial_conditions:
                limits[("initial", item.state)] = (item.range, m.Bounds())
        cases = self.contract.verification.sampling.explicit_cases
        self.unique([c.id for c in cases], "$.verification.sampling.explicit_cases", "case")
        for case in cases:
            path = f"$.verification.sampling.explicit_cases.{case.id}"
            given = {("parameters", k): v for k, v in case.parameters.items()}
            given |= {("initial", k): v for k, v in case.initial.items()}
            for key, value in given.items():
                if key not in limits:
                    self.error("link.input", path, f"unknown input {key[1]!r}")
                    continue
                allowed, bounds = limits[key]
                if not (allowed.min <= value <= allowed.max and satisfies(value, bounds)):
                    self.error("domain.case", path, f"{key[1]}={value!r} is outside the domain")

    def candidate(self) -> None:
        candidate = self.contract.candidate
        expected = m.ODE_ADAPTER if self.problem.domain == "ode" else m.PDE_ADAPTER
        if candidate.adapter != expected:
            self.error("candidate.adapter", "$.candidate.adapter", f"expected {expected!r}")
        if set(candidate.output_units) != set(self.states):
            self.error(
                "candidate.units", "$.candidate.output_units", "give one unit per state variable"
            )
            return
        for state, unit in candidate.output_units.items():
            if unit == self.units[state]:
                continue
            try:
                conversion_factor(unit, self.units[state])
            except UnitError as exc:
                self.error("candidate.units", f"$.candidate.output_units.{state}", str(exc))

    def run(self) -> list[Diagnostic]:
        self.symbols()
        if any(d.severity == "error" for d in self.found):
            return self.found
        self.parameters()
        if isinstance(self.problem, m.OdeProblem):
            self.ode(self.problem)
        else:
            self.pde(self.problem)
        if any(d.code.startswith("variable.") for d in self.found):
            return self.found
        self.oracles()
        self.claims()
        self.verification()
        self.candidate()
        if self.contract.metadata.review.status == "NOT_REVIEWED":
            self.add(
                "warning",
                "review.contract",
                "$.metadata.review",
                "no subject-matter review is recorded, so reports cannot be high-assurance",
            )
        return self.found


def validate_contract(contract: m.Contract) -> list[Diagnostic]:
    """Return every semantic finding, without raising."""
    return _Checker(contract).run()


def require_valid(contract: m.Contract) -> list[Diagnostic]:
    """Raise :class:`ContractError` if any finding is an error; otherwise return the findings."""
    findings = validate_contract(contract)
    errors = [item for item in findings if item.severity == "error"]
    if errors:
        raise ContractError(f"contract has {len(errors)} semantic error(s)", findings)
    return findings
