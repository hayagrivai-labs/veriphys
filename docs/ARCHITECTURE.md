# Architecture

```text
Scientific code / SciML model
          |
          v
Versioned scientific contract
(equations, units, assumptions, domain, IC/BC, invariants, oracle, tolerances)
          |
          v
Contract compiler / validation planner
          |
          +--> analytical and independent-reference checks
          +--> dimensional and invariant checks
          +--> numerical convergence / sensitivity checks
          +--> metamorphic relation checks
          +--> reviewed semantic mutation suite
          |
          v
Deterministic result aggregator
(PASS / FAIL / INCONCLUSIVE; every result scoped to named checks)
          |
          v
JSON report + SciProof evidence capture
```

## Trust boundaries

- The candidate system is untrusted.
- Scientific contract values and test rules must be reviewed/pinned; an LLM cannot silently modify them.
- LLM-generated tests/mutants are proposals, not trusted oracles.
- Test runners must execute candidate code in an isolated, resource-limited process before arbitrary-code support is advertised.
- A passing report proves only the listed properties for the stated contract and configuration. It does not validate that the contract is a faithful model of nature.

## Current starter implementation

The package contains one executable underdamped oscillator case with:

- an independent closed-form solution;
- a damping-energy monotonicity check;
- a scale metamorphic relation;
- five explicit semantic mutants;
- JSON output and pytest coverage.

This is a demonstration harness, not yet a general parser for arbitrary scientific code or AST-level mutation engine.
