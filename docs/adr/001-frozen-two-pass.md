# ADR-001: The plan is frozen before any candidate is read

Status: accepted, 2026-12-19

## Context

If the checks are chosen after looking at the program, they tend to confirm what the program does. This
applies to people and to language models alike.

## Decision

- Pass A, `create_plan(contract)`, takes a contract and nothing else. The result lists obligations,
  inputs, tolerances, seeds, budgets and the versions of all validators and oracles, and has a digest.
- Pass B, `run_assurance(contract, plan, candidate)`, first compiles the contract again and stops if the
  digest differs.
- Knowledge about a candidate may add input points through a supplemental document. That format has no
  field for a tolerance, a status or a deletion.

## Consequences

- A plan works only with the build that made it, because it contains a digest of the package sources.
- Adaptive search looks at outputs, so the points it visits depend on the candidate. The rules, seeds and
  budgets of the search are part of the frozen plan.
- Freezing does not show that the contract itself is good. Contract qualification and review address that.

Code: `planning/planner.py`, `assurance/executor.py`. Tests: `tests/security/test_planner_blindness.py`,
`tests/unit/test_planner.py`.
