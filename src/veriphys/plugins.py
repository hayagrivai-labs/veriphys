"""Interfaces for extensions, and a list of the extensions that are active.

A plugin is ordinary Python code that somebody installed on purpose and that passes an object to a
``register`` function, or to the class that uses it. VeriPhys never searches for plugins. Plugins
run in the verifier process with full rights, so they belong to the trusted computing base.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from veriphys.contracts.models import SCHEMA_VERSION
from veriphys.mutation.operators import OPERATORS, MutationOperator, register_operator
from veriphys.oracles.registry import BUILTINS, OracleProvider, register_oracle
from veriphys.problems import DiffusionProblem, OdeSystem
from veriphys.problems.adapter import CandidateAdapter
from veriphys.reporting.export import EXPORTERS, EvidenceExporter
from veriphys.runners.base import RunnerBackend
from veriphys.search.engine import AdaptiveSearch, SearchStrategy
from veriphys.validators.base import Validator
from veriphys.validators.registry import all_validators
from veriphys.validators.registry import register as register_validator

__all__ = [
    "CandidateAdapter",
    "EvidenceExporter",
    "MutationOperator",
    "OracleProvider",
    "PluginInfo",
    "RunnerBackend",
    "SearchStrategy",
    "Validator",
    "active_plugins",
    "register_operator",
    "register_oracle",
    "register_validator",
]

Kind = Literal["adapter", "exporter", "mutation", "oracle", "runner", "search", "validator"]

# Statically checked: both problem classes are adapters.
_ADAPTERS: tuple[type[CandidateAdapter], ...] = (OdeSystem, DiffusionProblem)


@dataclass(frozen=True)
class PluginInfo:
    """Facts about one extension. ``budget`` names what limits the resources it can use."""

    kind: Kind
    id: str
    version: str
    domains: tuple[str, ...]
    summary: str
    budget: str
    deterministic: bool = True
    requirements: tuple[str, ...] = ()
    dependencies: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    schema_versions: tuple[str, ...] = (SCHEMA_VERSION,)


def active_plugins() -> list[PluginInfo]:
    """Describe every packaged and registered extension, ordered by kind and id."""
    both = ("ode", "pde")
    rows = [
        PluginInfo("validator", item.id, item.version, tuple(sorted(item.domains)), item.summary,
                   "none of its own; its requests count against the contract's budgets",
                   item.deterministic)
        for item in all_validators()
    ]  # fmt: skip
    rows += [
        PluginInfo("oracle", item.name, item.version, (item.domain,), item.summary,
                   "runs once per distinct request", dependencies=item.known)
        for item in BUILTINS.values()
    ]  # fmt: skip
    rows += [
        PluginInfo("mutation", item.id, item.version, tuple(sorted(item.domains)), item.summary,
                   "max_mutants and max_seconds of the contract")
        for item in OPERATORS
    ]  # fmt: skip
    rows += [
        PluginInfo("adapter", item.adapter, SCHEMA_VERSION, (item.domain,),
                   (item.__doc__ or "").split("\n")[0], "grid limits of the contract schema")
        for item in (OdeSystem, DiffusionProblem)
    ]  # fmt: skip
    rows += [
        PluginInfo("exporter", item.id, item.version, both, item.summary, "size of the report")
        for item in EXPORTERS.values()
    ]
    rows.append(
        PluginInfo("search", AdaptiveSearch.id, AdaptiveSearch.version, both,
                   AdaptiveSearch.summary, "rounds, cases and shrink iterations of the contract")
    )  # fmt: skip
    rows.append(
        PluginInfo("runner", "docker", "1.0.0", both, "One container per batch of requests.",
                   "CPU, memory, time, process and output limits of the contract",
                   deterministic=False, requirements=("Docker Engine with Linux containers",))
    )  # fmt: skip
    return sorted(rows, key=lambda row: (row.kind, row.id))
