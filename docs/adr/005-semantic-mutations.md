# ADR-005: Mutants are reviewed scientific defects

Status: accepted, 2026-12-19

## Context

Random changes to syntax produce many mutants that do not run, do not matter or mean nothing to a scientist.
Rewriting arbitrary source also means generating and running code in the verifier.

## Decision

- Model mutants change the contract's parsed equations, for example by dropping a term, or the trusted solution's
  initial state or output. They run in the verifier, because they contain no user code.
- Program mutants of the benchmark corpus are literal replacements in correct programs. Each has a defect class, a
  description and an expected outcome that was committed before the first evaluation.
- There is no general source rewriting.
- The score is killed / (killed + survived). Equivalent, invalid, timed-out, failed and undecided mutants are
  counted separately.

## Consequences

- The score describes the checks of one contract against a list of defects. It is not a probability that a program
  is correct.

Code: `mutation/operators.py`, `mutation/engine.py`, `benchmarks/corpus/`. Tests:
`tests/meta_assurance/test_meta_suite.py`, `tests/integration/test_benchmarks.py`.
