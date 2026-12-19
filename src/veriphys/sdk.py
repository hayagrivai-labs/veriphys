"""The stable Python interface. Everything here is re-exported by ``import veriphys``."""

from __future__ import annotations

from pathlib import Path

from veriphys.assurance.engine import AssuranceResult, run_assurance
from veriphys.contracts.diagnostics import Diagnostic
from veriphys.contracts.digest import contract_digest
from veriphys.contracts.models import Contract
from veriphys.contracts.parser import read_contract
from veriphys.contracts.semantics import require_valid, validate_contract
from veriphys.errors import PlanIntegrityError
from veriphys.evidence.capsule import Capsule, read_capsule
from veriphys.evidence.replay import ReplayResult, replay_capsule
from veriphys.planning.models import FrozenPlan, plan_from_json
from veriphys.planning.planner import create_plan
from veriphys.planning.qualification import qualify, require_qualified
from veriphys.reporting.html import render_html
from veriphys.reporting.models import Report

__all__ = [
    "AssuranceResult",
    "Capsule",
    "Contract",
    "Diagnostic",
    "FrozenPlan",
    "ReplayResult",
    "Report",
    "contract_digest",
    "create_plan",
    "load_contract",
    "load_plan",
    "qualify",
    "render_html",
    "replay_capsule",
    "require_qualified",
    "run_assurance",
    "validate_contract",
    "verify_capsule",
]


def load_contract(path: str | Path) -> Contract:
    """Read a contract and reject it if it is malformed or contradicts its own declarations."""
    contract = read_contract(path)
    require_valid(contract)
    return contract


def load_plan(path: str | Path) -> FrozenPlan:
    """Read a frozen plan and check its own digest.

    Whether it belongs to a contract is checked when it is used.
    """
    plan = plan_from_json(Path(path).read_bytes())
    if plan.content_digest() != plan.plan_digest:
        raise PlanIntegrityError("plan content does not match its digest")
    return plan


def verify_capsule(path: str | Path) -> Capsule:
    """Check every checksum, schema and cross-reference of a capsule.

    Success means the capsule is internally consistent. It does not identify who made it.
    """
    return read_capsule(path)
