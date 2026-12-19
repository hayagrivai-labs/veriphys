"""Compile claims into obligations that a validator can check."""

from __future__ import annotations

from dataclasses import dataclass

from veriphys.contracts import models as m
from veriphys.contracts.semantics import NEEDS_TOLERANCE

INTERFACE_CLAIM = "candidate.interface"
CONFORMANCE_OBLIGATION = "candidate.interface.conformance"
REPEATABILITY_OBLIGATION = "candidate.interface.repeatability"


@dataclass(frozen=True)
class Obligation:
    """One machine-checkable duty derived from a claim."""

    id: str
    claim_id: str
    kind: str
    required: bool
    tolerance: str | None
    implicit: bool
    statement: str


def implicit_claim() -> m.Claim:
    """The claim every candidate must meet before any other evidence counts."""
    return m.Claim.model_construct(
        id=INTERFACE_CLAIM,
        statement=(
            "For every executed in-domain request the candidate returns a real, finite array of "
            "the declared shape, and repeating a request reproduces the output exactly."
        ),
        required=True,
        target="code_verification",
        applicability=m.Applicability(
            assumptions=(), conditions=(), scope="the requests executed in this run"
        ),
        predicate=m.DimensionalConsistency(kind="dimensional_consistency"),
    )


def compile_obligations(contract: m.Contract) -> list[Obligation]:
    """Return implicit obligations followed by those of each claim, in contract order.

    A claim without explicit obligations gets one, which inherits its requiredness and uses the
    tolerance named after the claim.
    """
    result = [
        Obligation(
            CONFORMANCE_OBLIGATION, INTERFACE_CLAIM, "output_conformance", True, None, True,
            "Every executed request returns a real, finite array of the declared shape.",
        ),
        Obligation(
            REPEATABILITY_OBLIGATION, INTERFACE_CLAIM, "repeatability", True, None, True,
            "Repeating the nominal request returns bit-identical output.",
        ),
    ]  # fmt: skip
    for claim in contract.claims:
        kind = claim.predicate.kind
        needs_tolerance = kind in NEEDS_TOLERANCE
        explicit = [item for item in contract.obligations if item.claim_id == claim.id]
        if not explicit:
            tolerance = claim.id if needs_tolerance else None
            result.append(
                Obligation(
                    claim.id, claim.id, kind, claim.required, tolerance, False, claim.statement
                )
            )
        for item in explicit:
            tolerance = (item.tolerance or claim.id) if needs_tolerance else None
            result.append(
                Obligation(item.id, claim.id, kind, item.required, tolerance, False,
                           claim.statement)
            )  # fmt: skip
    return result
