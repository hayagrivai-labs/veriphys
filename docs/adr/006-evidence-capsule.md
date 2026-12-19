# ADR-006: Evidence is a content-addressed archive

Status: accepted, 2026-12-19

## Context

A report without its inputs and outputs cannot be checked by someone else.

## Decision

- A capsule (`.vpe`) is a ZIP file with the contract, plan, report, both graphs, every request, every accepted output
  array, bounded logs and SHA-256 sums.
- Members are stored without compression, in a fixed order and with fixed timestamps. The same content gives the same
  bytes.
- The reader treats a capsule as hostile. It checks names, types and sizes, reads members into memory and never
  extracts files.
- Capsules are not signed in this release. Signing without key management would suggest more than it gives.

## Consequences

- `evidence verify` finds damage and partial changes. It also derives the report again from the contract, the plan and
  the check records, so a report cannot state more than its records support. This needs the build that made the capsule.
  For another build the result is `PARTLY VERIFIED`.
- Someone who rewrites all files and sums produces a consistent forgery. `evidence replay` judges the stored outputs
  again, compares every record and searches even if the report says that no search was requested. It finds a forged
  verdict. Only a rerun of the candidate finds forged outputs.
- To show who made a capsule, sign the file with a tool of your choice or record it with SciProof.

Code: `evidence/capsule.py`, `evidence/replay.py`. Tests: `tests/security/test_capsule.py`.
