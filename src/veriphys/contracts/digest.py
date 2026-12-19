"""Canonical form of a contract."""

from __future__ import annotations

from typing import Any

from veriphys.canonical import canonical_json, sha256_bytes
from veriphys.contracts.models import Contract


def contract_document(contract: Contract) -> dict[str, Any]:
    """Return plain data with every default made explicit."""
    return contract.model_dump(mode="json", by_alias=True)


def canonical_contract(contract: Contract) -> bytes:
    """Return the bytes that are hashed and stored in evidence capsules."""
    return canonical_json(contract_document(contract))


def contract_digest(contract: Contract) -> str:
    return sha256_bytes(canonical_contract(contract))
