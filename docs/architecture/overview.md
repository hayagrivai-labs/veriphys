# Architecture

```text
 contract.yaml ──► parser ──► semantics ──► planner ──► frozen plan ──► qualification
                                              │                             │
                                 no candidate up to this point              │ the plan must accept an accurate
                                                                            ▼ solution and reject noise
 candidate ──► copied, hashed ──► runner (Docker) ──► arrays ──► checks, search, shrinking
                                                                            │
                                  mutation analysis, meta-assurance ──► report ──► capsule, HTML
```

## Steps

1. **Contract.** `contracts/` parses YAML or JSON with limits, validates the structure, and checks units, domains, links between claims and oracles, and
   tolerances. Expressions have their own small grammar.
2. **Plan.** `planning/` and `obligations/` turn claims into obligations and concrete checks. The functions accept a contract and nothing else. The plan
   records the digests of the contract, of the registries and of the VeriPhys sources.
3. **Qualification.** The frozen checks are applied to an accurate numerical solution of the contract's own equations, and to the same solution with errors
   of its own size. A contract that rejects the first or accepts the second is refused.
4. **Execution.** `runners/` sends numeric requests to the candidate and receives arrays. `ExecutionSession` applies the budgets and stores every
   outcome under the digest of its request.
5. **Decision.** `validators/` maps a point to requests and the resulting arrays to a measurement. One function, `decide`, turns a measurement and its limit into a status.
   The same code serves fixed points, search, replay and mutation analysis.
6. **Report.** `assurance/` combines checks into obligations, claims and one overall status. `evidence/` writes the capsule. `reporting/` renders HTML.

## Modules

| Package | Responsibility |
|---|---|
| `contracts` | models, parser, units, expressions, semantic checks, digest |
| `planning`, `obligations` | frozen plans and qualification |
| `problems` | the two problem classes, their equations and reference solvers |
| `oracles` | trusted references and the dependency graph |
| `validators` | predicates and the decision rule |
| `search` | sampling, adaptive search and simplification of counterexamples |
| `runners` | Docker sandbox, packaged programs, recorded outputs, protocol |
| `mutation` | defective versions of the contract's model |
| `meta` | defects in the verifier itself |
| `assurance` | execution of a plan and combination of results |
| `evidence`, `reporting` | capsule, replay, report models, HTML |
| `benchmarks` | the corpus, its manifest and the evaluation |
| `integrations` | predictions that were computed elsewhere |
| `cli`, `sdk` | interfaces |

## Trust boundaries

The candidate, contract files, predictions, capsules and reports are untrusted. The candidate runs in a container and returns only framed arrays. A verdict from the candidate does not exist in the protocol.
See the [threat model](../security/threat-model.md).

## Status rules

- A check has the status `PASS`, `FAIL`, `INCONCLUSIVE`, `ERROR` or `NOT_RUN`.
- A claim fails if one of its checks fails. It passes only if all of them pass. An obligation is required exactly when its claim is, so no required claim can
  fail behind an overall `PASS`.
- `overall_status` is `PASS` only if every required claim passed. A failure takes precedence over an undecided check, and everything else prevents `PASS`.
- Mutation analysis, meta-assurance and the oracle graph are reported separately and never change a verdict.

Reasons for these choices are in the [decision records](../adr/README.md).
