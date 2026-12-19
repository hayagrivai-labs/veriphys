# Acceptance criteria and evidence

The project was built against a written list of acceptance criteria. This page says where each one is checked. *Local* means that the tests ran on Windows with
Python 3.11, 3.12 and 3.13. *CI* means that the check needs Linux with Docker and runs only in the workflow [`ci.yml`](../.github/workflows/ci.yml). *Not met* blocks version 1.0.0.

## Functions

| Criterion | Evidence | Where |
|---|---|---|
| Installation from source, wheel and sdist | job `package` | local, CI |
| Contracts in YAML and JSON, stable digests, safe failure | `test_parser.py`, `test_canonical.py` | local |
| Checks of units, domains, limits and links | `test_semantics.py`, `test_units.py`, `test_expressions.py` | local |
| Contracts that contradict themselves or cannot fail are refused | `test_qualification.py`, `test_engine.py` | local |
| Frozen plan, planner without access to a candidate | `test_planner.py`, `test_planner_blindness.py` | local |
| A run cannot change frozen obligations | `test_engine.py`, `test_planner.py` | local |
| ODE and PDE cases with refinement of mesh and time step | `test_benchmarks.py`, `test_references.py` | local, CI |
| Oracle graph with shared and unknown dependencies | `test_graph.py` | local |
| Separate outcomes for mutants | `test_benchmarks.py`, `test_meta_suite.py` | local |
| Counterexamples that can be replayed | `test_engine.py`, `test_docker.py` | local, CI |
| Defects in the verifier are noticed | `test_meta_suite.py` | local |
| Evidence capsules, also damaged ones | `test_capsule.py` | local |
| HTML report with escaped text | `test_html.py` | local |
| SciProof exchange without a dependency | `test_sciproof.py` with SciProof 0.8.0 | local, CI |

## Science

| Criterion | Evidence | Where |
|---|---|---|
| Assumptions, derivations and limits are written down | `derivation.md` of each case | local |
| Assumptions, derivations and limits are **reviewed** | none; every record says `NOT_REVIEWED` | **not met** |
| Expected outcomes are **reviewed** | none | **not met** |
| Correct programs are accepted, seeded defects are classified | [results](benchmarks/results.md); schemes above second order are an [exception](scientific-methods/heat-mms.md) | local, CI |
| All damping regimes; energy condition only where it applies | `test_references.py`, `test_semantics.py` | local |
| Claims about order name the refinement and the estimate | [validators](scientific-methods/validators.md) | local |
| No proof is claimed from samples; code verification is not validation | report text, `test_html.py` | local |

## Security

| Criterion | Evidence | Where |
|---|---|---|
| No candidate code in the verifier process | `test_planner_blindness.py` | local |
| Options of the container | `test_runners.py` compares the complete command | local |
| Behaviour of the container: user, capabilities, network, files, environment, limits | `test_docker.py` | CI |
| Archives, YAML, expressions and pickles | `test_capsule.py`, `test_parser.py`, `test_expressions.py`, `test_protocol.py` | local |
| Symbolic work and solvers have budgets | `test_qualification.py`, `test_expressions.py` | local |
| Bounded logs without credentials | `test_protocol.py`, `test_docker.py` | local, CI |

## The 24 adversarial cases

| Nr. | Case | Test |
|---|---|---|
| 1 | NaN and infinite parameters | `test_parser.py` |
| 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12 | complex, misshapen or swapped output, force and damping errors, wrong scale, initial value, interior value, step, boundary and spacing | `test_adversarial_candidates.py` |
| 13 | wrong reference formula | `test_engine.py` |
| 14, 15 | inverted comparison, limits weakened by 1e9 | `test_meta_suite.py`, `test_planner.py` |
| 16 | contract changed after freezing | `test_planner.py` |
| 17, 18 | report changed after the run, path traversal in a capsule | `test_capsule.py` |
| 19, 20, 21, 22 | network, host files, endless loop and memory, flood of output | `test_docker.py`, CI only |
| 23 | shared dependency called independent | `test_semantics.py` |
| 24 | supplemental check that tries to remove an obligation | `test_engine.py` |
