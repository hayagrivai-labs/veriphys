"""VeriPhys: claim-scoped assurance for computational science.

The public names are loaded on first use, so that ``import veriphys`` stays cheap.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from veriphys._version import __version__

if TYPE_CHECKING:
    from veriphys.sdk import (
        AssuranceResult,
        Capsule,
        Contract,
        Diagnostic,
        FrozenPlan,
        ReplayResult,
        Report,
        contract_digest,
        create_plan,
        load_contract,
        load_plan,
        qualify,
        render_html,
        replay_capsule,
        require_qualified,
        run_assurance,
        validate_contract,
        verify_capsule,
    )

__all__ = [
    "AssuranceResult",
    "Capsule",
    "Contract",
    "Diagnostic",
    "FrozenPlan",
    "ReplayResult",
    "Report",
    "__version__",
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


def __getattr__(name: str) -> Any:
    if name in __all__:
        from veriphys import sdk

        return getattr(sdk, name)
    raise AttributeError(f"module 'veriphys' has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(__all__)
