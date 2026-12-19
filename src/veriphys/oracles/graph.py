"""Oracle Independence Graph: what two evidence routes are known to share.

The result is descriptive. It is never turned into a probability or a score.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from veriphys.contracts.models import DIMENSIONS, Oracle, RouteClass
from veriphys.errors import ContractError
from veriphys.oracles.registry import effective_provenance

# Sharing one of these makes agreement between two routes close to meaningless.
DECISIVE_DIMENSIONS = frozenset({"implementation", "datasets"})

EDGE_TYPES = {
    "equations": "SHARES_EQUATION_DERIVATION",
    "implementation": "SHARES_CODE",
    "libraries": "SHARES_LIBRARY",
    "datasets": "SHARES_DATA",
    "discretisation": "SHARES_DISCRETISATION",
    "parameters": "SHARES_PARAMETERS",
    "conditions": "SHARES_CONDITIONS",
    "tolerances": "SHARES_TOLERANCE_SOURCE",
}


@dataclass(frozen=True)
class RouteAssessment:
    """How two oracles relate, and why."""

    first: str
    second: str
    relationship: RouteClass
    shared: Mapping[str, tuple[str, ...]]
    unknown: tuple[str, ...]
    paths: tuple[tuple[str, ...], ...]
    reasons: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "between": [self.first, self.second],
            "relationship": self.relationship,
            "shared": {name: list(items) for name, items in self.shared.items()},
            "unknown_dimensions": list(self.unknown),
            "ancestry_paths": [list(path) for path in self.paths],
            "reasons": list(self.reasons),
        }


class OracleGraph:
    """Provenance of every oracle in one contract."""

    def __init__(self, oracles: Sequence[Oracle]) -> None:
        self.oracles = {item.id: item for item in oracles}
        if len(self.oracles) != len(oracles):
            raise ContractError("oracle ids must be unique")
        self.provenance = {item.id: effective_provenance(item) for item in oracles}
        self.parents: dict[str, tuple[str, ...]] = {}
        for item in oracles:
            parents = (*item.provenance.derived_from, *item.provenance.reimplementation_of)
            missing = [name for name in parents if name not in self.oracles]
            if missing:
                raise ContractError(
                    f"oracle {item.id!r} derives from unknown oracle {missing[0]!r}"
                )
            self.parents[item.id] = parents
        for name in self.oracles:
            self._ancestors(name)

    def _ancestors(self, start: str) -> dict[str, tuple[str, ...]]:
        """Return each ancestor (and ``start`` itself) with the path that leads to it."""
        found: dict[str, tuple[str, ...]] = {start: (start,)}
        stack = [start]
        while stack:
            current = stack.pop()
            for parent in self.parents.get(current, ()):
                if parent == start:
                    raise ContractError(f"oracle {start!r} is its own ancestor")
                if parent not in found:
                    found[parent] = (*found[current], parent)
                    stack.append(parent)
        return found

    def assess(self, first: str, second: str) -> RouteAssessment:
        """Classify the relationship between two routes. Missing metadata gives UNKNOWN."""
        left, right = self.provenance[first], self.provenance[second]
        shared: dict[str, tuple[str, ...]] = {}
        unknown: list[str] = []
        for name in DIMENSIONS:
            a, b = left[name], right[name]
            common = tuple(sorted(set(a or ()) & set(b or ())))
            if common:
                shared[name] = common
            if a is None or b is None:
                unknown.append(name)
        ancestors_a, ancestors_b = self._ancestors(first), self._ancestors(second)
        paths = tuple(
            (*ancestors_a[name], *reversed(ancestors_b[name][:-1]))
            for name in sorted(set(ancestors_a) & set(ancestors_b))
        )
        decisive = sorted(DECISIVE_DIMENSIONS & set(shared))
        reviewed = all(
            self.oracles[name].provenance.review.status == "REVIEWED" for name in (first, second)
        )
        reasons: list[str] = []
        relationship: RouteClass
        if paths or decisive:
            relationship = "DEPENDENT"
            if paths:
                reasons.append("a recorded ancestry path connects the two routes")
            reasons += [f"both use the same {name}: {', '.join(shared[name])}" for name in decisive]
        elif shared:
            relationship = "PARTIALLY_DEPENDENT"
            reasons += [f"shared {name}: {', '.join(items)}" for name, items in shared.items()]
        elif unknown or not reviewed:
            relationship = "UNKNOWN"
            if not reviewed:
                reasons.append("the provenance of at least one route has not been reviewed")
        else:
            relationship = "INDEPENDENT_EVIDENCE_ROUTE"
            reasons.append(
                "reviewed provenance records no shared item in: " + ", ".join(DIMENSIONS)
            )
        if unknown:
            reasons.append("provenance is not recorded for: " + ", ".join(unknown))
        return RouteAssessment(
            first, second, relationship, shared, tuple(unknown), paths, tuple(reasons)
        )

    def assessments(self) -> list[RouteAssessment]:
        """Assess every unordered pair."""
        names = sorted(self.oracles)
        return [
            self.assess(first, second)
            for index, first in enumerate(names)
            for second in names[index + 1 :]
        ]

    def to_dict(self) -> dict[str, Any]:
        """Serialise nodes, typed edges and pairwise assessments."""
        nodes: dict[str, dict[str, Any]] = {}
        edges: list[dict[str, str]] = []
        for name, oracle in sorted(self.oracles.items()):
            provenance = self.provenance[name]
            nodes[f"oracle:{name}"] = {
                "type": "oracle",
                "kind": oracle.kind,
                "version": oracle.version,
                "review_status": oracle.provenance.review.status,
                "unknown_dimensions": [key for key in DIMENSIONS if provenance[key] is None],
            }
            for relation in ("derived_from", "reimplementation_of"):
                edges += [
                    {"from": f"oracle:{name}", "type": relation.upper(), "to": f"oracle:{parent}"}
                    for parent in getattr(oracle.provenance, relation)
                ]
            for dimension in DIMENSIONS:
                for item in provenance[dimension] or ():
                    key = f"{dimension}:{item}"
                    nodes[key] = {"type": "dependency", "dimension": dimension}
                    edges.append({"from": f"oracle:{name}", "type": "DEPENDS_ON", "to": key})
        assessments = self.assessments()
        for pair in assessments:
            edges += [
                {
                    "from": f"oracle:{pair.first}",
                    "type": EDGE_TYPES[dimension],
                    "to": f"oracle:{pair.second}",
                }
                for dimension in pair.shared
            ]
        return {
            "schema": "veriphys.oracle_graph",
            "schema_version": "1.0",
            "nodes": nodes,
            "edges": edges,
            "assessments": [pair.to_dict() for pair in assessments],
            "note": (
                "Classes describe recorded provenance only. UNKNOWN is the default when metadata "
                "is missing or unreviewed; no probability of independence is implied."
            ),
        }
