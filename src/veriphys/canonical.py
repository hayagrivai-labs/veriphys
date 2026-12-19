"""Canonical JSON and SHA-256 digests.

The canonical form is JSON with sorted keys, no insignificant whitespace, UTF-8 output, shortest
round-trip floats and no NaN or infinity. Negative zero is written as zero. The rules are
documented in docs/contracts/canonicalisation.md; they are not RFC 8785.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any


def _normalise(value: Any) -> Any:
    if value is None or isinstance(value, (bool, str, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("canonical JSON cannot represent NaN or infinity")
        return 0.0 if value == 0 else value
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise TypeError("canonical JSON object keys must be strings")
        return {key: _normalise(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_normalise(item) for item in value]
    raise TypeError(f"canonical JSON cannot represent {type(value).__name__}")


def canonical_json(value: Any) -> bytes:
    """Serialise plain JSON data to its canonical byte form."""
    return json.dumps(
        _normalise(value),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def sha256_bytes(data: bytes) -> str:
    """Return ``sha256:<hex>`` for raw bytes."""
    return "sha256:" + hashlib.sha256(data).hexdigest()


def digest(value: Any) -> str:
    """Return the digest of the canonical JSON form of ``value``."""
    return sha256_bytes(canonical_json(value))


def round_sig(value: float, digits: int = 12) -> float:
    """Round to significant digits so that frozen inputs do not depend on the platform."""
    rounded = float(f"{value:.{digits}g}")
    return 0.0 if rounded == 0 else rounded
