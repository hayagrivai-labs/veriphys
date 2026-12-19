"""Helpers shared by the tests."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

from veriphys.assurance.engine import AssuranceResult, assure
from veriphys.benchmarks.corpus import get_case
from veriphys.contracts.digest import contract_document
from veriphys.contracts.models import Contract
from veriphys.contracts.parser import parse_contract_data
from veriphys.contracts.semantics import validate_contract
from veriphys.planning.models import FrozenPlan
from veriphys.planning.planner import create_plan
from veriphys.reporting.models import CandidateIdentity, CheckRecord, Report
from veriphys.runners.candidate import CandidateSource
from veriphys.runners.local import TrustedPackageRunner

EXAMPLES = Path(__file__).parents[1] / "examples"


def contract_of(case: str) -> Contract:
    return get_case(case).contract


def edit(contract: Contract, change: Callable[[dict[str, Any]], Any]) -> Contract:
    """Return a structurally valid copy with a change applied to its document."""
    document = contract_document(contract)
    change(document)
    return parse_contract_data(document)


def errors(contract: Contract) -> set[str]:
    return {item.code for item in validate_contract(contract) if item.severity == "error"}


def program(text: str, label: str = "test/candidate") -> CandidateSource:
    return CandidateSource(label, "candidate", "solve", {"candidate.py": text.encode("utf-8")})


def variant(case: str, base: str, *replacements: tuple[str, str]) -> CandidateSource:
    """A correct corpus program with replacements. Each anchor must occur exactly once."""
    text = get_case(case).sources[base]
    for old, new in replacements:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return program(text)


def test_runner(source: CandidateSource, contract: Contract) -> TrustedPackageRunner:
    """The tests' own programs are trusted, so they may run without the Docker sandbox."""
    return TrustedPackageRunner(source, frozenset({source.digest}), contract.verification.runner)


test_runner.__test__ = False  # type: ignore[attr-defined]


@lru_cache(maxsize=16)
def plan_of(case: str) -> FrozenPlan:
    return create_plan(contract_of(case))


def judge(
    contract: Contract,
    source: CandidateSource,
    *,
    evidence: Path | None = None,
    search: bool = False,
    supplemental: bytes | None = None,
) -> AssuranceResult:
    return assure(
        contract,
        create_plan(contract),
        test_runner(source, contract),
        CandidateIdentity(label=source.label, digest=source.digest),
        evidence_path=evidence,
        supplemental=supplemental,
        search=search,
        mutation=False,
        meta=False,
    )


def checks(report: Report) -> Mapping[str, CheckRecord]:
    return {item.check_id: item for item in report.checks}


def statuses(report: Report) -> Mapping[str, str]:
    """Obligation verdicts by id."""
    return {item.id: item.status for item in report.obligations}
