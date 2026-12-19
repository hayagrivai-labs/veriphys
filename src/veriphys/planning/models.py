"""The frozen verification plan."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field, ValidationError

from veriphys.canonical import canonical_json, digest
from veriphys.contracts.models import Budgets, RunnerPolicy, Search, StrictModel, Tolerance
from veriphys.contracts.parser import parse_document
from veriphys.errors import ContractError, PlanError
from veriphys.problems.points import CasePoint

PLAN_SCHEMA_VERSION = "1.0"
BLIND_STATEMENT = (
    "Created from the contract and the trusted registries only. The planner accepts no candidate "
    "path, source, output or test."
)


class PlannedPoint(StrictModel):
    """An input point that Pass B must evaluate."""

    origin: Literal["nominal", "explicit", "boundary", "quasi_random"]
    parameters: dict[str, float]
    initial: dict[str, float]

    def to_point(self) -> CasePoint:
        return CasePoint(dict(self.parameters), dict(self.initial))


class PlannedObligation(StrictModel):
    id: str
    claim_id: str
    kind: str
    required: bool
    implicit: bool
    statement: str


class PlannedCheck(StrictModel):
    """One check. ``mode`` is ``fixed`` for listed points and ``search`` for a bounded search.

    ``required`` says whether the obligation's own verdict needs this check. Whether the obligation
    is required for the overall verdict is recorded on the obligation.
    """

    id: str
    obligation_id: str
    claim_id: str
    kind: str
    mode: Literal["fixed", "search"]
    required: bool
    validator_id: str
    validator_version: str
    oracle_ids: tuple[str, ...]
    tolerance: Tolerance | None
    points: tuple[PlannedPoint, ...]
    excluded_points: int
    seed: int
    strategy: str


class RegistryEntry(StrictModel):
    id: str
    version: str
    digest: str


class PlannerIdentity(StrictModel):
    name: Literal["veriphys.planning"]
    version: str
    source_digest: str


class FrozenPlan(StrictModel):
    """Immutable output of Pass A. ``created_at`` is metadata and is not part of the digest."""

    schema_: Literal["veriphys.frozen_plan"] = Field(alias="schema")
    schema_version: Literal["1.0"]
    contract_id: str
    contract_version: str
    contract_digest: str
    candidate_blind: Literal[True]
    candidate_blind_statement: str
    planner: PlannerIdentity
    validators: tuple[RegistryEntry, ...]
    oracles: tuple[RegistryEntry, ...]
    random_seed: int
    obligations: Annotated[tuple[PlannedObligation, ...], Field(min_length=1)]
    checks: Annotated[tuple[PlannedCheck, ...], Field(min_length=1)]
    search: Search
    budgets: Budgets
    runner: RunnerPolicy
    created_at: str
    plan_digest: str

    def document(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True)

    def content_digest(self) -> str:
        """Digest of everything except the timestamp and the digest field itself."""
        data = self.document()
        del data["created_at"], data["plan_digest"]
        return digest(data)

    def to_json(self) -> bytes:
        return canonical_json(self.document())


def plan_from_json(data: bytes) -> FrozenPlan:
    """Read a plan document. Integrity is checked by ``verify_plan``."""
    try:
        document = parse_document(data, is_json=True)
        return FrozenPlan.model_validate_json(canonical_json(document))
    except ContractError as exc:
        raise PlanError(f"plan is not readable: {exc}") from exc
    except ValidationError as exc:
        first = exc.errors(include_url=False, include_input=False)[0]
        where = ".".join(str(part) for part in first["loc"])
        raise PlanError(f"plan does not match its schema at {where}: {first['msg']}") from exc
