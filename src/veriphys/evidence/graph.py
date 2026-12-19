"""The evidence graph: which results support which claim, down to stored outputs."""

from __future__ import annotations

from typing import Any

from veriphys.reporting.models import Report


def evidence_graph(report: Report) -> dict[str, Any]:
    """Build the graph from a report. It contains no information the report lacks."""
    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, str]] = []

    def link(source: str, kind: str, target: str) -> None:
        edges.append({"from": source, "type": kind, "to": target})

    for claim in report.claims:
        nodes[f"claim:{claim.id}"] = {
            "type": "claim", "status": claim.status, "required": claim.required
        }  # fmt: skip
    for item in report.obligations:
        name = f"obligation:{item.id}"
        nodes[name] = {"type": "obligation", "status": item.status, "required": item.required}
        link(f"claim:{item.claim_id}", "DECOMPOSES_TO", name)
    for check in report.checks:
        name = f"check:{check.check_id}"
        nodes[name] = {"type": "check", "status": check.status, "mode": check.mode}
        link(f"obligation:{check.obligation_id}", "CHECKED_BY", name)
        validator = f"validator:{check.validator_id}@{check.validator_version}"
        nodes[validator] = {"type": "validator"}
        link(name, "USES_VALIDATOR", validator)
        for oracle in check.oracle_ids:
            nodes[f"oracle:{oracle}"] = {"type": "oracle"}
            link(name, "USES_ORACLE", f"oracle:{oracle}")
        for request in check.request_digests:
            nodes[f"run:{request}"] = {"type": "run"}
            link(name, "BASED_ON", f"run:{request}")
    for request, path in report.artifacts.items():
        nodes.setdefault(f"run:{request}", {"type": "run"})
        nodes[f"artifact:{path}"] = {"type": "artifact"}
        link(f"run:{request}", "PRODUCED", f"artifact:{path}")
    return {
        "schema": "veriphys.evidence_graph",
        "schema_version": "1.0",
        "nodes": nodes,
        "edges": edges,
    }
