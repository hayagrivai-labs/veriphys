# Benchmark protocol

Corpus version 1.0.0. The results are in [results.md](results.md).

## Purpose

The corpus answers two questions about VeriPhys itself: does it notice seeded scientific defects, and does it leave correct programs alone? It does not measure how
good a user's program is, and it does not rank other tools.

## Content

| Suite | Case | Correct programs | Seeded programs |
|---|---|---|---|
| `ode-core` | exponential decay, harmonic oscillator, damped oscillator | 9 | 48 |
| `pde-mms-1d` | 1-D heat equation with a manufactured solution | 3 | 18 |

Each case has a contract, a derivation, at least two correct programs built on different methods, a list of seeded defects, a review record and
limitations. The manifest stores a checksum for every file. `python scripts/generate.py --check` fails if one changes without the manifest.

## What was fixed before the first evaluation

The commit `feat(benchmarks): preregister corpus 1.0.0` contains the contracts, limits, sampling seeds, budgets, programs, defects and the expected outcome of each
program. The first evaluation ran after that commit. No limit and no expected outcome has been changed since then.

The same people wrote the validators, the defects and the expectations. Preregistration prevents tuning to the results. It does not make the corpus independent.

## Outcomes

| Outcome | Meaning | Counted as |
|---|---|---|
| `KILLED` | a required check failed | detected |
| `SURVIVED` | all required checks passed | not detected |
| `EQUIVALENT_CANDIDATE` | all checks passed, and the case documents why the change cannot matter within its scope | excluded |
| `INVALID`, `TIMEOUT`, `ERROR`, `INCONCLUSIVE` | no judgement was possible | excluded and listed |

The detection count is `KILLED / (KILLED + SURVIVED)`. Excluded programs are always shown next to it. The number is not a probability.

## Rules for changes

1. A change to a contract, limit, program, seed or expectation needs a new corpus version and an entry in the changelog with the reason.
2. A surviving mutant stays in the corpus.
3. A new case needs the files listed above. Its review record starts as `NOT_REVIEWED`.
4. Only a named person with knowledge of the field can change a review record. The pull request must link to the review.

## Run it

```bash
veriphys benchmark list
veriphys benchmark run ode-core --jobs 4 --out ode-core.json
veriphys benchmark run ode-core --runner docker --out ode-core-docker.json
```

The default runner executes only programs whose digest belongs to the packaged corpus. It is not a sandbox and refuses everything else.

## Not covered

- There is no held-out set. All cases are public, and the validators were developed with them in view.
- There is no comparison with other tools. The ablation in the results compares parts of VeriPhys with each other.
- Memory use and CPU time are not measured.
