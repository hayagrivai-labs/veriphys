"""The closed set of validators that can contribute to a verdict.

Plugins are added with :func:`register` by explicitly installed code. Candidate directories are
never searched.
"""

from __future__ import annotations

from veriphys.canonical import digest
from veriphys.errors import PlanError
from veriphys.validators import library
from veriphys.validators.base import Validator

CONFORMANCE_ID = "interface.output_conformance"
CONFORMANCE_VERSION = "1.0.0"

_VALIDATORS: dict[tuple[str, str], Validator] = {}


def register(validator: Validator) -> None:
    """Register a validator for its claim kind and domains; duplicates are refused."""
    for domain in validator.domains:
        key = (validator.kind, domain)
        if key in _VALIDATORS:
            raise PlanError(f"a validator for {key} is already registered")
        _VALIDATORS[key] = validator


for _validator in (
    library.ReferenceAgreement(),
    library.DifferentialAgreement(),
    library.InvariantQuantity(),
    library.InitialCondition(),
    library.BoundaryCondition(),
    library.FlowDefect(),
    library.DiffusionResidual(),
    library.ConvergenceOrder(),
    library.MetamorphicTransform(),
    library.StateBounds(),
    library.ParameterSensitivity(),
    library.DimensionalConsistency(),
    library.Repeatability(),
):
    register(_validator)


_PACKAGED_COUNT = len(_VALIDATORS)


def has_added_validators() -> bool:
    return len(_VALIDATORS) > _PACKAGED_COUNT


def validator_for(kind: str, domain: str) -> Validator:
    """Return the validator for a claim kind in a problem domain."""
    try:
        return _VALIDATORS[(kind, domain)]
    except KeyError:
        raise PlanError(f"no validator supports {kind!r} for {domain!r} problems") from None


def all_validators() -> list[Validator]:
    """Return each registered validator once, ordered by id."""
    return sorted({item.id: item for item in _VALIDATORS.values()}.values(), key=lambda v: v.id)


def registry_snapshot() -> list[dict[str, str]]:
    """Describe the validator registry for a plan."""
    rows = [{"id": CONFORMANCE_ID, "version": CONFORMANCE_VERSION}]
    rows += [{"id": item.id, "version": item.version} for item in all_validators()]
    details = {item.id: [item.summary, *item.assumptions] for item in all_validators()}
    return [
        {**row, "digest": digest({**row, "text": details.get(row["id"], [])})}
        for row in sorted(rows, key=lambda row: row["id"])
    ]
