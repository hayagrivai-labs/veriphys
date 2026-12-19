"""Exceptions raised by VeriPhys. Each carries the CLI exit code documented in docs/cli.md."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, ClassVar

if TYPE_CHECKING:
    from veriphys.contracts.diagnostics import Diagnostic


class VeriPhysError(Exception):
    """Base class. The default exit code means "infrastructure error"."""

    exit_code: ClassVar[int] = 3


class ContractError(VeriPhysError):
    """The contract is malformed, unsupported, ambiguous or self-contradictory."""

    exit_code = 4

    def __init__(self, message: str, diagnostics: Sequence[Diagnostic] = ()) -> None:
        super().__init__(message)
        self.diagnostics = tuple(diagnostics)


class ExpressionError(ContractError):
    """An expression is outside the restricted grammar."""


class UnitError(ContractError):
    """A unit string or a dimensional combination is invalid."""


class UnitScaleError(UnitError):
    """Two units have the same dimension but a different size."""


class DomainViolationError(ContractError):
    """An input point lies outside the domain the contract declares."""


class PlanError(VeriPhysError):
    """A verification plan cannot be created or read."""

    exit_code = 4


class PlanIntegrityError(PlanError):
    """A frozen plan was altered, or something tried to weaken it."""


class ReportError(VeriPhysError):
    """A report is malformed or internally inconsistent."""

    exit_code = 4


class RunnerError(VeriPhysError):
    """Execution infrastructure failed. This is never a scientific FAIL."""


class RunnerUnavailableError(RunnerError):
    """No runner that is allowed to execute this candidate is available."""


class SandboxPolicyError(RunnerError):
    """A request would break the execution policy, e.g. untrusted code without a sandbox."""


class CapsuleError(VeriPhysError):
    """An evidence capsule is unreadable, unsafe to read, or fails integrity checks."""

    exit_code = 5
