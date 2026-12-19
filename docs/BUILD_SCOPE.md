# Build scope: what we are actually shipping

## Product definition

VeriPhys is a local-first, open-source, contract-driven test and assurance harness for scientific Python code and scientific-ML components.

The essential product loop is:

1. Declare the intended mathematical problem and its admissible domain.
2. Pin assumptions, units, initial/boundary conditions, parameters, invariants, oracle and tolerances.
3. Run deterministic checks against analytical, manufactured, independently implemented or metamorphic references.
4. Apply scientifically meaningful mutants to test the strength of the verification suite.
5. Audit the reference/oracle and its tolerance before trusting it.
6. Export machine-readable results and hand evidence/provenance to SciProof.

## Do not build now

- A generic AI scientist or physics simulator.
- An LLM-based judge that assigns correctness.
- A new experiment tracker, provenance ledger, badge service or evidence store (SciProof already exists).
- A universal six-domain physics framework.
- An arbitrary-code execution service or hosted SaaS.
- A broad web dashboard before the CLI and SDK are dependable.

## Immediate engineering backlog

1. Replace the starter-only oscillator case with a versioned contract schema and validator registry.
2. Add unit/dimensional analysis using Pint.
3. Add exact/manufactured solution adapters and independent solver comparisons.
4. Add test-oracle checks: initial conditions, equation residuals, convergence of the reference, tolerance sensitivity and reference implementation cross-checks.
5. Add a plugin API for reviewed semantic mutation operators.
6. Add property-based input generation with Hypothesis and minimisation of counterexamples.
7. Add report schema versioning and SciProof capture integration.
8. Build a curated benchmark with correct cases, seeded defects, invalid oracles and ambiguous cases; publish expected labels and an independent review record.

## Acceptance criteria for the first useful release

- The correct baseline passes.
- Every non-equivalent seeded mutant is either detected or explicitly reported as an undetected mutant.
- Oracle defects are not silently treated as candidate-code failures.
- An inconclusive run cannot be reported as a pass.
- Re-running the same fixed case produces a schema-stable report.
- The report states exactly which properties were tested and not tested.
- It runs locally on Windows, Linux and macOS CPU-only.
- All code, test definitions and benchmark metadata are publicly available under compatible licences.
