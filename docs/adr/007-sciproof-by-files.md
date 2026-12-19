# ADR-007: SciProof and VeriPhys exchange files

Status: accepted, 2026-12-19

## Context

[SciProof](https://github.com/hayagrivai-labs/sciproof) records what a command read and wrote. VeriPhys judges
scientific claims. Both are useful alone.

## Decision

- VeriPhys writes a JSON report and a capsule. SciProof can capture both as outputs of a command.
- Neither package imports the other or needs the other's schema.

## Consequences

- The integration is a documented command and a test that uses the published SciProof package.
- A SciProof record shows which files a run produced. It does not add scientific evidence.

See [the SciProof guide](../integrations/sciproof.md).
