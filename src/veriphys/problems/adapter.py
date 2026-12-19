"""What the rest of the package needs from a problem class to talk to a candidate."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

from veriphys.problems.points import CasePoint, DomainAxis
from veriphys.runners.protocol import ExecutionRequest, FloatArray


class CandidateAdapter(Protocol):
    """Turns input points into requests and says what the returned array means.

    A new adapter also needs a problem type in the contract schema and matching validators.
    """

    domain: str
    #: Versioned name of the calling convention, as written in contracts.
    adapter: str
    axes: tuple[DomainAxis, ...]
    #: Factors from the candidate's output units to contract units.
    output_scale: FloatArray

    @property
    def components(self) -> tuple[str, ...]:
        """Names of the output components, in order."""

    def nominal(self) -> CasePoint:
        """The central input point."""

    def request(
        self,
        point: CasePoint,
        *,
        config: Mapping[str, bool | int | float | str] | None = None,
        replicate: int = 0,
        resolution: int | None = None,
    ) -> ExecutionRequest:
        """Describe one run of the candidate, including the expected output shape."""
