# Architecture decision records

| ADR | Decision |
|---|---|
| [001](001-frozen-two-pass.md) | The plan is frozen from the contract before any candidate is read |
| [002](002-candidates-only-in-the-sandbox.md) | Candidate code runs only in the Docker sandbox |
| [003](003-claim-scoped-verdicts.md) | Verdicts belong to claims; there is no correctness badge or score |
| [004](004-oracle-dependency-graph.md) | Oracle relationships come from recorded provenance and default to UNKNOWN |
| [005](005-semantic-mutations.md) | Mutants are reviewed scientific defects, not random syntax changes |
| [006](006-evidence-capsule.md) | Evidence is a content-addressed, deterministic, unsigned archive |
| [007](007-sciproof-by-files.md) | SciProof and VeriPhys exchange files and do not import each other |
| [008](008-licences.md) | Apache-2.0 for software and for the original benchmark cases |
