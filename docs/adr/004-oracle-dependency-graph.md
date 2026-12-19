# ADR-004: Oracle relationships come from recorded provenance

Status: accepted, 2026-12-19

## Context

Two references that agree may share a formula, a library or a mistake. Agreement then says less than it seems
to. How much less cannot be computed from metadata.

## Decision

- Each oracle records what it depends on in eight dimensions: equations, implementation, libraries, datasets,
  discretisation, parameters, conditions and tolerances.
- Each pair is put in one of four classes. `DEPENDENT`: common ancestry, code or data. `PARTIALLY_DEPENDENT`:
  something else is shared. `UNKNOWN`: metadata is missing or unreviewed. `INDEPENDENT_EVIDENCE_ROUTE`: complete,
  reviewed metadata without a shared item.
- A contract may assert a class. An assertion that the metadata does not support makes the contract invalid.
- No number is derived from the graph.

## Consequences

- `UNKNOWN` is common, and that is intended.
- The graph repeats what authors recorded. Invented metadata is not detected. This is one of the two blind spots
  that the meta-assurance suite lists.

Code: `oracles/graph.py`, `oracles/registry.py`. Tests: `tests/unit/test_semantics.py`, `tests/unit/test_graph.py`.
