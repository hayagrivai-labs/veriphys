# VeriPhys

VeriPhys checks whether a scientific program does what a written contract claims. You state the equation, the input range, the claims and the limits. VeriPhys
freezes a list of checks from that contract before it sees your program. Then it runs the program in a sandbox, looks for inputs at which a claim fails,
and stores the evidence in a file that others can verify and replay.

It handles initial value problems for ordinary differential equations and 1-D diffusion with a manufactured solution.

> **Alpha version, 1.0.0a1.** No domain expert outside the project has reviewed the benchmark cases. The [release status](https://github.com/hayagrivai-labs/veriphys/blob/main/docs/release-status.md) lists what is missing for 1.0.0.

## Install

Python 3.11 to 3.13.

```bash
python -m pip install veriphys==1.0.0a1
```

Mind the last letter: the package `veriphy` is a different project by other authors.

Candidates run only in Docker, with an engine for Linux containers. Everything else works without it.

```bash
veriphys runner build-image
veriphys doctor
```

## Use

```bash
veriphys init demo
cd demo
veriphys plan contract.yaml --out plan.json
veriphys run contract.yaml --plan plan.json --candidate candidate.py:solve --evidence run.vpe --report report.html
veriphys evidence verify run.vpe
veriphys evidence replay run.vpe
```

The [tutorial](https://github.com/hayagrivai-labs/veriphys/blob/main/docs/tutorial.md) goes through these steps and then breaks the program. To judge numbers from a model that cannot run in the sandbox, use
[supplied predictions](https://github.com/hayagrivai-labs/veriphys/blob/main/docs/integrations/predictions.md).

## What a result means

| Result | Exit code | Meaning |
|---|---|---|
| `PASS` | 0 | every required claim held at all tested inputs |
| `FAIL` | 1 | a required claim is contradicted; the report shows an input |
| `INCONCLUSIVE`, `NOT_RUN` | 2 | no decision was possible |
| `ERROR` | 3 | the infrastructure failed, for example no sandbox |

`PASS` is not a proof. It covers the stated claims, at the tested points, with the stated limits. It does not show that the equation describes nature, and VeriPhys does
not certify anything.

## How it works

- **Contract.** A YAML or JSON file with units, domains, claims, limits with reasons, and the origin of every reference.
- **Frozen plan.** The planner accepts a contract and nothing else. The plan is refused if an accurate solution of the contract's own equations would not pass it, or if noise would.
- **Checks.** Comparison with references, residuals, conserved or monotone quantities, initial and boundary data, symmetry relations, order of convergence, parameter sensitivity and bounds.
- **Oracle graph.** It records what the references share. Two references that use the same formula are not presented as independent. Missing information counts as unknown.
- **Search.** Further inputs are tried near the weakest points. A violation is simplified and run again.
- **Mutation analysis.** The same checks are applied to defective versions of the model, to show what they can detect.
- **Meta-assurance.** Defects are put into VeriPhys itself, to show that its own controls notice them.

No language model takes part in a verdict, and no check needs the network.

## Benchmark

Corpus 1.0.0 has 12 correct programs and 66 programs with a seeded defect. The expected outcome of each was committed before the first evaluation.

| Suite | Correct programs accepted | Seeded defects detected | Excluded as equivalent |
|---|---|---|---|
| `ode-core` | 9 of 9 | 44 of 45 | 3 |
| `pde-mms-1d` | 3 of 3 | 16 of 17 | 1 |

The authors of VeriPhys wrote the checks, the defects and the expectations, so these counts do not predict how it performs on other programs. A comparison with a reference alone
detects 53 of the 60. See the [full results](https://github.com/hayagrivai-labs/veriphys/blob/main/docs/benchmarks/results.md) and the [protocol](https://github.com/hayagrivai-labs/veriphys/blob/main/docs/benchmarks/protocol.md).

## Documentation

The [website](https://hayagrivai-labs.github.io/veriphys/) has all pages with a search, and the reports of a correct and a wrong solver.

- [Tutorial](https://github.com/hayagrivai-labs/veriphys/blob/main/docs/tutorial.md), [command line](https://github.com/hayagrivai-labs/veriphys/blob/main/docs/cli.md), [contract reference](https://github.com/hayagrivai-labs/veriphys/blob/main/docs/contracts/reference.md)
- Methods: [validators](https://github.com/hayagrivai-labs/veriphys/blob/main/docs/scientific-methods/validators.md), [search and mutation](https://github.com/hayagrivai-labs/veriphys/blob/main/docs/scientific-methods/search-and-mutation.md), [meta-assurance](https://github.com/hayagrivai-labs/veriphys/blob/main/docs/scientific-methods/meta-assurance.md)
- [Architecture](https://github.com/hayagrivai-labs/veriphys/blob/main/docs/architecture/overview.md), [extensions](https://github.com/hayagrivai-labs/veriphys/blob/main/docs/architecture/plugins.md), [decisions](https://github.com/hayagrivai-labs/veriphys/blob/main/docs/adr/README.md)
- [Threat model](https://github.com/hayagrivai-labs/veriphys/blob/main/docs/security/threat-model.md), [sandbox](https://github.com/hayagrivai-labs/veriphys/blob/main/docs/security/sandbox.md)
- Integrations: [GitHub Actions](https://github.com/hayagrivai-labs/veriphys/blob/main/docs/integrations/github-actions.md), [SciProof](https://github.com/hayagrivai-labs/veriphys/blob/main/docs/integrations/sciproof.md), [predictions](https://github.com/hayagrivai-labs/veriphys/blob/main/docs/integrations/predictions.md)
- [Acceptance criteria and evidence](https://github.com/hayagrivai-labs/veriphys/blob/main/docs/acceptance.md), [independent review of the code](https://github.com/hayagrivai-labs/veriphys/blob/main/docs/research/INDEPENDENT_REVIEW.md), [prior art](https://github.com/hayagrivai-labs/veriphys/blob/main/docs/research/PRIOR_ART.md)

## Python

```python
import veriphys

contract = veriphys.load_contract("contract.yaml")
plan = veriphys.create_plan(contract)
result = veriphys.run_assurance(contract, plan, "candidate.py:solve", evidence_path="run.vpe")
print(result.report.overall_status)
```

## Take part

Reviewers with knowledge of numerical methods are especially welcome. See [CONTRIBUTING](https://github.com/hayagrivai-labs/veriphys/blob/main/CONTRIBUTING.md), [GOVERNANCE](https://github.com/hayagrivai-labs/veriphys/blob/main/GOVERNANCE.md) and the [code of conduct](https://github.com/hayagrivai-labs/veriphys/blob/main/CODE_OF_CONDUCT.md).
Report vulnerabilities in private as described in [SECURITY](https://github.com/hayagrivai-labs/veriphys/blob/main/SECURITY.md).

Apache License 2.0. Cite with [CITATION.cff](https://github.com/hayagrivai-labs/veriphys/blob/main/CITATION.cff).
