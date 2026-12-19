"""Stable, serializable result models used by VeriPhys validators."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

Status = Literal["PASS", "FAIL", "INCONCLUSIVE"]


@dataclass(frozen=True)
class CheckResult:
    """One bounded check; a PASS only covers the stated predicate."""

    check_id: str
    status: Status
    summary: str
    observed: Any = None
    threshold: Any = None
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class VerificationReport:
    """Aggregate report whose scope and unchecked properties remain explicit."""

    product: str
    version: str
    case_id: str
    checks: list[CheckResult] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    @property
    def status(self) -> Status:
        statuses = {check.status for check in self.checks}
        if "FAIL" in statuses:
            return "FAIL"
        if not self.checks or "INCONCLUSIVE" in statuses:
            return "INCONCLUSIVE"
        return "PASS"

    def add(self, check: CheckResult) -> None:
        self.checks.append(check)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": "veriphys.report",
            "schema_version": "0.1",
            "product": self.product,
            "version": self.version,
            "case_id": self.case_id,
            "created_at": self.created_at,
            "status": self.status,
            "checks": [check.to_dict() for check in self.checks],
            "limitations": list(self.limitations),
            "interpretation": (
                "PASS means only that the listed checks passed for this case and configuration. "
                "It is not proof that the mathematical model represents reality."
            ),
        }
