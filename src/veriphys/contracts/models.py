"""Pydantic models of contract schema 1.0.

Contracts are validated from JSON in strict mode, so ``true`` is never accepted as a number and
text is never coerced. NaN and infinity are rejected everywhere.
"""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

SCHEMA_NAME = "veriphys.contract"
SCHEMA_VERSION = "1.0"

ODE_ADAPTER = "veriphys.adapter.ode.v1"
PDE_ADAPTER = "veriphys.adapter.pde1d.v1"

Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9_.\-]{0,127}$")]
Symbol = Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,31}$")]
Text = Annotated[str, StringConstraints(min_length=1, max_length=4000)]
Expression = Annotated[str, StringConstraints(min_length=1, max_length=2000)]
Unit = Annotated[str, StringConstraints(min_length=1, max_length=80)]
SemVer = Annotated[str, StringConstraints(pattern=r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.\-]+)?$")]

RouteClass = Literal["INDEPENDENT_EVIDENCE_ROUTE", "PARTIALLY_DEPENDENT", "DEPENDENT", "UNKNOWN"]


class StrictModel(BaseModel):
    """Immutable, closed and strict."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)


class Review(StrictModel):
    """Human review state. It is separate from any technical independence analysis."""

    model_config = ConfigDict(
        json_schema_extra={
            "if": {"properties": {"status": {"const": "REVIEWED"}}},
            "then": {
                "required": ["reviewers", "reference"],
                "properties": {"reviewers": {"minItems": 1}, "reference": {"type": "string"}},
            },
        }
    )

    status: Literal["NOT_REVIEWED", "REVIEWED"]
    reviewers: tuple[Text, ...] = ()
    reference: Text | None = None

    @model_validator(mode="after")
    def _name_the_review(self) -> Self:
        if self.status == "REVIEWED" and not (self.reviewers and self.reference):
            raise ValueError("REVIEWED needs at least one reviewer and a reference to the review")
        return self


class Metadata(StrictModel):
    id: Identifier
    title: Text
    version: SemVer
    authors: Annotated[tuple[Text, ...], Field(min_length=1)]
    description: Text
    tags: tuple[Identifier, ...] = ()
    review: Review


class Variable(StrictModel):
    symbol: Symbol
    role: Literal["independent", "state"]
    unit: Unit
    description: Text


class Bounds(StrictModel):
    gt: float | None = None
    gte: float | None = None
    lt: float | None = None
    lte: float | None = None


class Range(StrictModel):
    min: float
    max: float


class Parameter(StrictModel):
    """``name`` is the key given to the candidate; ``symbol`` is used in expressions."""

    name: Symbol
    symbol: Symbol
    unit: Unit
    nominal: float
    constraint: Bounds
    range: Range
    description: Text


class InitialValue(StrictModel):
    """Initial value of one ODE state variable."""

    state: Symbol
    symbol: Symbol
    nominal: float
    range: Range


class Assumption(StrictModel):
    id: Identifier
    statement: Text
    review: Review


class Equation(StrictModel):
    """Human-readable statement of the model; the machine-readable form is separate."""

    id: Identifier
    display: Text


class OdeGrid(StrictModel):
    start: float
    stop: float
    samples: Annotated[int, Field(ge=5, le=20001)]


class ProblemBase(StrictModel):
    variables: Annotated[tuple[Variable, ...], Field(min_length=2, max_length=16)]
    parameters: Annotated[tuple[Parameter, ...], Field(max_length=16)]
    equations: Annotated[tuple[Equation, ...], Field(min_length=1)]
    assumptions: Annotated[tuple[Assumption, ...], Field(min_length=1)]
    exclusions: tuple[Text, ...] = ()


class OdeProblem(ProblemBase):
    """First-order system ``d(state)/d(independent) = derivative expression``."""

    domain: Literal["ode"]
    derivatives: Annotated[dict[Symbol, Expression], Field(min_length=1)]
    initial_conditions: Annotated[tuple[InitialValue, ...], Field(min_length=1)]
    grid: OdeGrid


class PdeGrid(StrictModel):
    stop: Annotated[float, Field(gt=0)]
    nodes: Annotated[int, Field(ge=5, le=401)]
    diffusion_number: Annotated[float, Field(gt=0, le=0.5)]


class PdeProblem(ProblemBase):
    """``u_t = diffusivity * u_xx + source`` on ``0 <= x <= length`` with Dirichlet data."""

    domain: Literal["pde"]
    form: Literal["diffusion_1d"]
    space: Symbol
    time: Symbol
    field: Symbol
    diffusivity: Symbol
    length: Symbol
    source: Expression
    initial: Expression
    boundary_left: Expression
    boundary_right: Expression
    grid: PdeGrid


Problem = Annotated[OdeProblem | PdeProblem, Field(discriminator="domain")]


class Condition(StrictModel):
    """Restricts a claim to part of the declared domain."""

    parameter: Symbol
    bound: Bounds


class Applicability(StrictModel):
    assumptions: tuple[Identifier, ...]
    conditions: tuple[Condition, ...] = ()
    scope: Text


class ReferenceAgreement(StrictModel):
    kind: Literal["reference_agreement"]
    oracle: Identifier


class DifferentialAgreement(StrictModel):
    kind: Literal["differential_agreement"]
    oracle: Identifier


class Invariant(StrictModel):
    kind: Literal["invariant"]
    quantity: Expression
    unit: Unit
    relation: Literal["constant", "nonincreasing", "nondecreasing"]


class DimensionalConsistency(StrictModel):
    kind: Literal["dimensional_consistency"]


class InitialCondition(StrictModel):
    kind: Literal["initial_condition"]


class BoundaryCondition(StrictModel):
    kind: Literal["boundary_condition"]


class ResidualBound(StrictModel):
    kind: Literal["residual_bound"]


class ConvergenceOrder(StrictModel):
    """``levels`` are step sizes (ODE, passed as ``config[step_key]``) or node counts (PDE)."""

    kind: Literal["convergence_order"]
    oracle: Identifier
    step_key: Identifier | None = None
    levels: Annotated[tuple[float, ...], Field(min_length=3, max_length=8)]
    expected: float
    minimum: float
    maximum: float


class MetamorphicRelation(StrictModel):
    """Transform the inputs; the output must transform as ``expected`` says.

    In ``expected`` each state symbol denotes the untransformed output.
    """

    kind: Literal["metamorphic_relation"]
    constants: Annotated[dict[Symbol, float], Field(min_length=1)]
    parameters: dict[Symbol, Expression] = {}
    initial_conditions: dict[Symbol, Expression] = {}
    expected: Annotated[dict[Symbol, Expression], Field(min_length=1)]


class StabilityOrDomain(StrictModel):
    """``abs(state) <= bound`` over the whole sampled interval."""

    kind: Literal["stability_or_domain"]
    bounds: Annotated[dict[Symbol, Expression], Field(min_length=1)]


class ParameterSensitivity(StrictModel):
    """The response to a relative perturbation of each parameter must match the oracle's."""

    kind: Literal["parameter_sensitivity"]
    oracle: Identifier
    relative_step: Annotated[float, Field(gt=0, le=0.2)]


Predicate = Annotated[
    ReferenceAgreement
    | DifferentialAgreement
    | Invariant
    | DimensionalConsistency
    | InitialCondition
    | BoundaryCondition
    | ResidualBound
    | ConvergenceOrder
    | MetamorphicRelation
    | StabilityOrDomain
    | ParameterSensitivity,
    Field(discriminator="kind"),
]


class Claim(StrictModel):
    id: Identifier
    statement: Text
    required: bool
    target: Literal["code_verification", "solution_verification", "specification"]
    applicability: Applicability
    predicate: Predicate


class Tolerance(StrictModel):
    """``error <= absolute + relative * norm(reference)``, per component, in declared units."""

    absolute: Annotated[float, Field(ge=0)]
    relative: Annotated[float, Field(ge=0)]
    norm: Literal["max", "rms"]
    rationale: Text


class ObligationSpec(StrictModel):
    """Optional explicit obligation; otherwise one is compiled from each claim."""

    id: Identifier
    claim_id: Identifier
    required: bool
    tolerance: Identifier | None = None


class ExpressionOracle(StrictModel):
    type: Literal["expression"]
    expressions: Annotated[dict[Symbol, Expression], Field(min_length=1)]


class BuiltinOracle(StrictModel):
    type: Literal["builtin"]
    name: Identifier


DIMENSIONS = (
    "equations",
    "implementation",
    "libraries",
    "datasets",
    "discretisation",
    "parameters",
    "conditions",
    "tolerances",
)


class Provenance(StrictModel):
    """Where an oracle comes from.

    For each dimension, ``null`` means *not known*, and an empty list means *none, as stated*.
    """

    derivation_reference: Text | None = None
    equations: tuple[Text, ...] | None = None
    implementation: tuple[Text, ...] | None = None
    libraries: tuple[Text, ...] | None = None
    datasets: tuple[Text, ...] | None = None
    discretisation: tuple[Text, ...] | None = None
    parameters: tuple[Text, ...] | None = None
    conditions: tuple[Text, ...] | None = None
    tolerances: tuple[Text, ...] | None = None
    derived_from: tuple[Identifier, ...] = ()
    reimplementation_of: tuple[Identifier, ...] = ()
    review: Review


class Oracle(StrictModel):
    id: Identifier
    version: SemVer
    kind: Literal["analytical", "manufactured", "numerical"]
    description: Text
    implementation: Annotated[ExpressionOracle | BuiltinOracle, Field(discriminator="type")]
    provenance: Provenance


class OracleRelationship(StrictModel):
    """An author's assertion about two oracles. It is checked against recorded provenance."""

    between: Annotated[tuple[Identifier, ...], Field(min_length=2, max_length=2)]
    asserted: RouteClass
    justification: Text


class ExplicitCase(StrictModel):
    """A point the author wants tested, e.g. a regime change. Omitted inputs are nominal."""

    id: Identifier
    parameters: dict[Symbol, float] = {}
    initial: dict[Symbol, float] = {}
    reason: Text


class Sampling(StrictModel):
    explicit_cases: Annotated[tuple[ExplicitCase, ...], Field(max_length=32)] = ()
    boundary_cases: bool
    quasi_random_cases: Annotated[int, Field(ge=0, le=256)]


class Search(StrictModel):
    enabled: bool
    required: bool
    rounds: Annotated[int, Field(ge=1, le=10)]
    cases_per_round: Annotated[int, Field(ge=1, le=64)]
    shrink_iterations: Annotated[int, Field(ge=0, le=20)]


class Budgets(StrictModel):
    """Contract budgets. System hard caps may be stricter."""

    max_cases: Annotated[int, Field(ge=1, le=5000)]
    max_mutants: Annotated[int, Field(ge=0, le=200)]
    max_seconds: Annotated[float, Field(gt=0, le=3600)]


class RunnerPolicy(StrictModel):
    backend: Literal["docker"]
    network: Literal["disabled"]
    cpu_limit: Annotated[float, Field(gt=0, le=8)]
    memory_limit_mb: Annotated[int, Field(ge=64, le=8192)]
    batch_seconds: Annotated[float, Field(gt=0, le=900)]
    case_seconds: Annotated[float, Field(gt=0, le=300)]
    max_output_mb: Annotated[int, Field(ge=1, le=256)]


class Verification(StrictModel):
    random_seed: Annotated[int, Field(ge=0, le=2**63 - 1)]
    tolerances: Annotated[dict[Identifier, Tolerance], Field(min_length=1)]
    sampling: Sampling
    search: Search
    budgets: Budgets
    runner: RunnerPolicy


class Candidate(StrictModel):
    """Interface only. The candidate's location is never part of a contract."""

    adapter: Literal["veriphys.adapter.ode.v1", "veriphys.adapter.pde1d.v1"]
    callable: Symbol
    output_units: dict[Symbol, Unit]
    config: dict[Identifier, bool | int | float | str] = {}


class Contract(StrictModel):
    """Root of a ``veriphys.contract`` document."""

    schema_: Literal["veriphys.contract"] = Field(alias="schema")
    schema_version: Literal["1.0"]
    metadata: Metadata
    problem: Problem
    claims: Annotated[tuple[Claim, ...], Field(min_length=1, max_length=64)]
    obligations: Annotated[tuple[ObligationSpec, ...], Field(max_length=128)] = ()
    oracles: Annotated[tuple[Oracle, ...], Field(max_length=32)] = ()
    oracle_relationships: tuple[OracleRelationship, ...] = ()
    verification: Verification
    candidate: Candidate
    limitations: Annotated[tuple[Text, ...], Field(min_length=1)]

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        allow_inf_nan=False,
        populate_by_name=False,
        title="VeriPhys scientific contract 1.0",
    )
