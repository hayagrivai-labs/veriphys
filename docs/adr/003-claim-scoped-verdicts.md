# ADR-003: Verdicts belong to claims

Status: accepted, 2026-12-19

## Context

"The code is correct" is not something a finite number of runs can show. One number for "confidence" hides
which evidence exists and which is missing.

## Decision

- Every check has one of five states: `PASS`, `FAIL`, `INCONCLUSIVE`, `ERROR`, `NOT_RUN`.
- `FAIL` needs a valid measurement that violates a named predicate. A crash of the infrastructure is
  `ERROR`. Missing evidence is `INCONCLUSIVE` or `NOT_RUN`.
- An obligation, a claim and the report combine these states with one function, `combine`. A required item
  that is not `PASS` prevents an overall `PASS`.
- An obligation is required exactly when its claim is. Otherwise a required claim could fail through an optional
  obligation while the report as a whole says `PASS`.
- The assurance profile lists each kind of evidence separately. There is no combined score.
- No component lets a language model decide or change a state.

## Consequences

- A correct program gets `INCONCLUSIVE` when a required search did not run.
- Each report repeats what a `PASS` means and that no physical validation took place.

Code: `reporting/models.py`, `validators/decision.py`. Tests: `tests/scientific/test_decisions.py`.
