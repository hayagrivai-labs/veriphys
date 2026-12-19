"""Pass A: compile a contract into a frozen plan without seeing any candidate.

The signature of :func:`create_plan` is the architectural rule: there is no argument through which
a candidate path, source, output or test could arrive, and no module here imports a candidate
loader or an execution backend.
"""

from __future__ import annotations

from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from veriphys._version import __version__
from veriphys.canonical import digest, sha256_bytes
from veriphys.contracts.digest import contract_digest
from veriphys.contracts.models import Claim, Contract
from veriphys.contracts.semantics import require_valid
from veriphys.errors import PlanError, PlanIntegrityError
from veriphys.obligations.compiler import Obligation, compile_obligations, implicit_claim
from veriphys.oracles.registry import build_oracles
from veriphys.oracles.registry import registry_snapshot as oracle_snapshot
from veriphys.planning.models import (
    BLIND_STATEMENT,
    FrozenPlan,
    PlannedCheck,
    PlannedObligation,
    PlannedPoint,
    PlannerIdentity,
    RegistryEntry,
)
from veriphys.problems import CasePoint, ProblemView, build_problem, require_inside
from veriphys.search.sampling import (
    boundary_points,
    derive_seed,
    quasi_random_points,
    varying,
)
from veriphys.validators.base import CheckContext
from veriphys.validators.registry import (
    CONFORMANCE_ID,
    CONFORMANCE_VERSION,
    validator_for,
)
from veriphys.validators.registry import registry_snapshot as validator_snapshot


@lru_cache(maxsize=1)
def verifier_digest() -> str:
    """Digest of the installed package sources, independent of line endings."""
    root = Path(__file__).resolve().parents[1]
    files = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if path.is_file() and "__pycache__" not in relative and path.suffix != ".pyc":
            files[relative] = sha256_bytes(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest(files)


def oracle_of(claim: Claim) -> str | None:
    """Return the oracle id a claim depends on, if any."""
    return getattr(claim.predicate, "oracle", None)


def sample_points(contract: Contract, problem: ProblemView) -> list[tuple[str, CasePoint]]:
    """Choose the shared point set: nominal, explicit, boundary, then quasi-random."""
    sampling = contract.verification.sampling
    nominal = problem.nominal()
    chosen: list[tuple[str, CasePoint]] = [("nominal", nominal)]
    for case in sampling.explicit_cases:
        point = CasePoint(
            {**nominal.parameters, **case.parameters}, {**nominal.initial, **case.initial}
        )
        chosen.append(("explicit", point))
    if sampling.boundary_cases:
        chosen += [("boundary", point) for point in boundary_points(nominal, problem.axes)]
    seed = derive_seed(contract.verification.random_seed, "fixed-points")
    chosen += [
        ("quasi_random", point)
        for point in quasi_random_points(nominal, problem.axes, sampling.quasi_random_cases, seed)
    ]
    seen = []
    result = []
    for origin, point in chosen:
        require_inside(point, problem.axes)
        if point.to_dict() not in seen:
            seen.append(point.to_dict())
            result.append((origin, point))
    return result


def _points_for(
    obligation: Obligation, context: CheckContext, shared: list[tuple[str, CasePoint]]
) -> tuple[list[PlannedPoint], int]:
    validator = validator_for(obligation.kind, context.problem.domain)
    selected = shared
    if validator.point_set == "nominal":
        selected = shared[:1]
    elif validator.point_set == "few":
        quasi = [item for item in shared if item[0] == "quasi_random"][:2]
        selected = [item for item in shared if item[0] in ("nominal", "explicit")] + quasi
    usable = [item for item in selected if validator.applicable(context, item[1])]
    points = [
        PlannedPoint.model_validate({"origin": origin, **point.to_dict()})
        for origin, point in usable
    ]
    return points, len(selected) - len(usable)


def _checks_for(
    obligation: Obligation,
    claim: Claim,
    contract: Contract,
    problem: ProblemView,
    shared: list[tuple[str, CasePoint]],
) -> list[PlannedCheck]:
    policy = contract.verification
    seed = derive_seed(policy.random_seed, obligation.id)
    if obligation.kind == "output_conformance":
        return [
            PlannedCheck(
                id=f"{obligation.id}.all_requests",
                obligation_id=obligation.id,
                claim_id=obligation.claim_id,
                kind=obligation.kind,
                mode="fixed",
                required=True,
                validator_id=CONFORMANCE_ID,
                validator_version=CONFORMANCE_VERSION,
                oracle_ids=(),
                tolerance=None,
                points=(),
                excluded_points=0,
                seed=seed,
                strategy="examines the outcome of every request executed by any check",
            )
        ]
    validator = validator_for(obligation.kind, problem.domain)
    tolerance = policy.tolerances[obligation.tolerance] if obligation.tolerance else None
    oracle = None if obligation.implicit else oracle_of(claim)
    evaluators = build_oracles(contract, problem)
    context = CheckContext(problem, claim, tolerance, evaluators[oracle] if oracle else None)
    points, excluded = _points_for(obligation, context, shared)
    if not points:
        raise PlanError(
            f"obligation {obligation.id!r} applies to none of the sampled points; "
            "widen the domain, relax its conditions or add an explicit case"
        )
    common: dict[str, Any] = {
        "obligation_id": obligation.id,
        "claim_id": obligation.claim_id,
        "kind": obligation.kind,
        "validator_id": validator.id,
        "validator_version": validator.version,
        "oracle_ids": (oracle,) if oracle else (),
        "tolerance": tolerance,
    }
    checks = [
        PlannedCheck(
            id=f"{obligation.id}.fixed",
            mode="fixed",
            required=True,
            points=tuple(points),
            excluded_points=excluded,
            seed=seed,
            strategy="nominal, explicit, boundary and rotated Halton points",
            **common,
        )
    ]
    # Without an input that can vary, the fixed points already cover the whole domain.
    if policy.search.enabled and validator.searchable and varying(problem.axes):
        checks.append(
            PlannedCheck(
                id=f"{obligation.id}.search",
                mode="search",
                required=policy.search.required,
                points=(),
                excluded_points=0,
                seed=derive_seed(policy.random_seed, f"{obligation.id}:search"),
                strategy=(
                    "adaptive: 30% exploration by rotated Halton points, 70% around the points "
                    "with the largest error-to-limit ratio in a box that shrinks each round"
                ),
                **common,
            )
        )
    return checks


def _entries(rows: list[dict[str, str]]) -> tuple[RegistryEntry, ...]:
    return tuple(RegistryEntry.model_validate(row) for row in rows)


def create_plan(contract: Contract) -> FrozenPlan:
    """Validate a contract and freeze its verification plan.

    The same contract, registries and package sources always give the same ``plan_digest``.
    """
    require_valid(contract)
    problem = build_problem(contract)
    claims = {claim.id: claim for claim in contract.claims}
    obligations = compile_obligations(contract)
    shared = sample_points(contract, problem)
    checks: list[PlannedCheck] = []
    for item in obligations:
        claim = implicit_claim() if item.implicit else claims[item.claim_id]
        checks += _checks_for(item, claim, contract, problem, shared)
    draft = FrozenPlan(
        schema="veriphys.frozen_plan",
        schema_version="1.0",
        contract_id=contract.metadata.id,
        contract_version=contract.metadata.version,
        contract_digest=contract_digest(contract),
        candidate_blind=True,
        candidate_blind_statement=BLIND_STATEMENT,
        planner=PlannerIdentity(
            name="veriphys.planning", version=__version__, source_digest=verifier_digest()
        ),
        validators=_entries(validator_snapshot()),
        oracles=_entries(oracle_snapshot()),
        random_seed=contract.verification.random_seed,
        obligations=tuple(
            PlannedObligation(
                id=item.id,
                claim_id=item.claim_id,
                kind=item.kind,
                required=item.required,
                implicit=item.implicit,
                statement=item.statement,
            )
            for item in obligations
        ),
        checks=tuple(checks),
        search=contract.verification.search,
        budgets=contract.verification.budgets,
        runner=contract.verification.runner,
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        plan_digest="",
    )
    return draft.model_copy(update={"plan_digest": draft.content_digest()})


def verify_plan(plan: FrozenPlan, contract: Contract) -> None:
    """Refuse a plan that was altered, belongs to another contract, or is weaker than it should be.

    Planning is deterministic, so the plan is also rebuilt from the contract. That catches a plan
    that was weakened and then given a fresh, self-consistent digest.
    """
    if plan.content_digest() != plan.plan_digest:
        raise PlanIntegrityError("plan content does not match its recorded digest")
    if plan.contract_digest != contract_digest(contract):
        raise PlanIntegrityError("plan was frozen for a different contract; create a new plan")
    if plan.planner.source_digest != verifier_digest():
        raise PlanIntegrityError(
            f"plan was frozen by a different build of VeriPhys ({plan.planner.version}); "
            "create a new plan with this build"
        )
    if create_plan(contract).plan_digest != plan.plan_digest:
        raise PlanIntegrityError("plan differs from the one this contract compiles to")
