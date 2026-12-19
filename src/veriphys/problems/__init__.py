"""Trusted numerical views of the problem a contract declares."""

from __future__ import annotations

from veriphys.contracts.models import Contract, OdeProblem
from veriphys.problems.ode import OdeSystem
from veriphys.problems.pde import DiffusionProblem
from veriphys.problems.points import CasePoint, DomainAxis, is_inside, require_inside

ProblemView = OdeSystem | DiffusionProblem

__all__ = [
    "CasePoint",
    "DiffusionProblem",
    "DomainAxis",
    "OdeSystem",
    "ProblemView",
    "build_problem",
    "is_inside",
    "require_inside",
]


def build_problem(contract: Contract) -> ProblemView:
    """Create the numerical view for a contract."""
    if isinstance(contract.problem, OdeProblem):
        return OdeSystem(contract)
    return DiffusionProblem(contract)
