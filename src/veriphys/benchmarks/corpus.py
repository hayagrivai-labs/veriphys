"""Load the packaged benchmark corpus and check it against its manifest.

Corpus files are data until a runner executes them. Only programs listed here, with exactly these
bytes, may use the trusted runner.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal, Self, TypeVar

from pydantic import Field, ValidationError, model_validator

from veriphys.canonical import canonical_json, sha256_bytes
from veriphys.contracts.digest import contract_digest
from veriphys.contracts.models import Contract, Identifier, SemVer, StrictModel, Text
from veriphys.contracts.parser import parse_contract_data, parse_document
from veriphys.errors import ContractError, VeriPhysError
from veriphys.runners.candidate import CandidateSource

ROOT = Path(__file__).with_name("corpus")
MANIFEST = "manifest.json"
SUITE_VERSIONS = {"ode-core": "1.0.0", "pde-mms-1d": "1.0.0"}

FileName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*\.py$")]
Expected = Literal["KILLED", "SURVIVED", "EQUIVALENT_CANDIDATE"]


class CorpusError(VeriPhysError):
    """The installed corpus is incomplete or was modified."""

    exit_code = 5


class Replacement(StrictModel):
    """Replace one exact piece of source text that occurs exactly once."""

    old: str
    new: str


class ProgramMutant(StrictModel):
    """A reviewed defect in a correct program, with the outcome expected beforehand."""

    id: Identifier
    defect_class: Identifier = Field(alias="class")
    base: FileName
    description: Text
    replace: Replacement
    expected: Expected
    detected_by: tuple[str, ...] = ()
    reason: Text | None = None


class MutantDocument(StrictModel):
    schema_: Literal["veriphys.mutants"] = Field(alias="schema")
    schema_version: Literal["1.0"]
    mutants: Annotated[tuple[ProgramMutant, ...], Field(min_length=1)]


class CaseDocument(StrictModel):
    schema_: Literal["veriphys.benchmark_case"] = Field(alias="schema")
    schema_version: Literal["1.0"]
    id: str
    version: SemVer
    title: Text
    licence: Literal["Apache-2.0"]
    authors: tuple[Text, ...]
    origin: Text
    correct: Annotated[dict[FileName, Text], Field(min_length=2)]
    limitations: tuple[Text, ...]


ReviewState = Literal["NOT_REVIEWED", "REVIEWED"]


class CaseReview(StrictModel):
    schema_: Literal["veriphys.review"] = Field(alias="schema")
    schema_version: Literal["1.0"]
    assumptions: ReviewState
    derivation: ReviewState
    tolerances: ReviewState
    oracle_provenance: ReviewState
    expected_outcomes: ReviewState
    reviewers: tuple[Text, ...]
    notes: Text

    @model_validator(mode="after")
    def _name_the_reviewers(self) -> Self:
        states = (self.assumptions, self.derivation, self.tolerances, self.oracle_provenance,
                  self.expected_outcomes)  # fmt: skip
        if "REVIEWED" in states and not self.reviewers:
            raise ValueError("a reviewed item needs a named reviewer")
        return self


@dataclass(frozen=True)
class BenchmarkCase:
    """One benchmark problem with its correct programs and seeded defects."""

    suite: str
    name: str
    document: CaseDocument
    review: CaseReview
    contract: Contract
    mutants: tuple[ProgramMutant, ...]
    sources: Mapping[str, str]

    def correct(self, name: str) -> CandidateSource:
        return self._source(name, self.sources[name], f"{self.document.id}/{name}")

    def mutant(self, mutant: ProgramMutant) -> CandidateSource:
        """Apply the replacement. The anchor must occur exactly once."""
        source = self.sources[mutant.base]
        if source.count(mutant.replace.old) != 1:
            raise CorpusError(f"anchor of mutant {mutant.id!r} does not occur exactly once")
        text = source.replace(mutant.replace.old, mutant.replace.new)
        return self._source(mutant.base, text, f"{self.document.id}/{mutant.id}")

    def _source(self, name: str, text: str, label: str) -> CandidateSource:
        entry = self.contract.candidate.callable
        return CandidateSource(label, name[:-3], entry, {name: text.encode("utf-8")})


@dataclass(frozen=True)
class BenchmarkSuite:
    name: str
    version: str
    cases: tuple[BenchmarkCase, ...]


Model = TypeVar("Model", bound=StrictModel)


def _read(path: Path) -> bytes:
    return path.read_bytes().replace(b"\r\n", b"\n")


def _document(model: type[Model], path: Path) -> Model:
    try:
        return model.model_validate_json(canonical_json(parse_document(_read(path), is_json=False)))
    except (ContractError, ValidationError) as exc:
        raise CorpusError(f"{path.name} of case {path.parent.name!r} is not valid: {exc}") from exc


def corpus_files() -> dict[str, str]:
    """Digest of every corpus file by relative path."""
    return {
        path.relative_to(ROOT).as_posix(): sha256_bytes(_read(path))
        for path in sorted(ROOT.rglob("*"))
        if path.is_file() and path.name != MANIFEST and "__pycache__" not in path.parts
    }


def _load_case(suite: str, folder: Path) -> BenchmarkCase:
    document = _document(CaseDocument, folder / "benchmark.yaml")
    mutants = _document(MutantDocument, folder / "mutants.yaml").mutants
    contract = parse_contract_data(parse_document(_read(folder / "contract.yaml"), is_json=False))
    sources = {name: _read(folder / "candidates" / name).decode() for name in document.correct}
    if document.id != f"{suite}/{folder.name}":
        raise CorpusError(f"case id {document.id!r} does not match its folder")
    if len({item.id for item in mutants}) != len(mutants):
        raise CorpusError(f"case {document.id!r} has duplicate mutant ids")
    for item in mutants:
        if item.base not in sources:
            raise CorpusError(f"mutant {item.id!r} changes an unknown program")
        if (item.expected == "KILLED") != bool(item.detected_by):
            raise CorpusError(f"mutant {item.id!r} needs detected_by exactly when KILLED")
        if item.expected != "KILLED" and item.reason is None:
            raise CorpusError(f"mutant {item.id!r} needs a reason for {item.expected}")
    return BenchmarkCase(
        suite,
        folder.name,
        document,
        _document(CaseReview, folder / "review.yaml"),
        contract,
        mutants,
        sources,
    )


def _load() -> dict[str, BenchmarkSuite]:
    return {
        suite: BenchmarkSuite(
            suite,
            version,
            tuple(
                _load_case(suite, folder)
                for folder in sorted((ROOT / suite).iterdir())
                if folder.is_dir()
            ),
        )
        for suite, version in SUITE_VERSIONS.items()
    }


def build_manifest() -> dict[str, Any]:
    """Describe the corpus as it is on disk. Used by ``scripts/generate.py``."""
    return {
        "schema": "veriphys.corpus_manifest",
        "schema_version": "1.0",
        "suites": {
            name: {
                "version": suite.version,
                "cases": {
                    case.name: {
                        "version": case.document.version,
                        "contract_digest": contract_digest(case.contract),
                        "correct_programs": len(case.document.correct),
                        "mutants": len(case.mutants),
                        "licence": case.document.licence,
                    }
                    for case in suite.cases
                },
            }
            for name, suite in _load().items()
        },
        "files": corpus_files(),
    }


@lru_cache(maxsize=1)
def load_corpus() -> dict[str, BenchmarkSuite]:
    """Load every suite after checking each file against the packaged manifest."""
    try:
        manifest = json.loads((ROOT / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CorpusError("the corpus manifest is missing or unreadable") from exc
    if manifest.get("files") != corpus_files():
        raise CorpusError("corpus files do not match the packaged manifest")
    return _load()


def get_case(name: str) -> BenchmarkCase:
    """Find a case by name, or by ``suite/name``."""
    for suite in load_corpus().values():
        for case in suite.cases:
            if name in (case.name, case.document.id):
                return case
    raise CorpusError(f"there is no benchmark case {name!r}")


@lru_cache(maxsize=1)
def trusted_digests() -> frozenset[str]:
    """Digests of the only programs the trusted runner may execute."""
    digests = set()
    for suite in load_corpus().values():
        for case in suite.cases:
            digests |= {case.correct(name).digest for name in case.document.correct}
            digests |= {case.mutant(item).digest for item in case.mutants}
    return frozenset(digests)
