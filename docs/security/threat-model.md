# Threat model

## What is protected

1. The host of the person who runs VeriPhys: files, credentials, network access.
2. The verdict: a candidate, a contract file or a capsule must not be able to change how it is judged.
3. The evidence: damage and partial changes to a capsule must be noticed.

## Who is not trusted

| Input | Assumption |
|---|---|
| Candidate program | Hostile. It may attack the host, the verifier and its own result stream. |
| Contract and supplemental files | Possibly malformed or hostile as documents. Their scientific content is judged by review. |
| Predictions, capsules and report files | Hostile archives and JSON. |
| Text in reports | Hostile for the HTML page and for terminals. |

The authors of a contract are trusted to state the claim they mean. A contract can ask for little. The report therefore lists every claim, limit
and limitation, and a contract without a recorded review cannot lead to a high-assurance profile.

## Trusted computing base

The VeriPhys package and its dependencies, the Python interpreter, the Docker Engine, the container runtime, the Linux kernel and the runner image.
A flaw in one of them, such as a container escape, is outside what VeriPhys can prevent. Run untrusted programs on a machine or a virtual machine
without credentials if an escape would be serious.

## Defences

| Attack | Defence | Tests |
|---|---|---|
| The candidate reads files or credentials | container without host mounts except its own source, the inputs and the plan; no inherited environment, and the proxy settings of the Docker client are overridden | `test_docker.py`, `test_runners.py` |
| The candidate uses the network | `--network none` | `test_docker.py` |
| The candidate gains privileges | user 65532, no capabilities, `no-new-privileges`, seccomp required, read-only root | `test_docker.py`, `test_runners.py` |
| The candidate exhausts memory, processes, time or disk | limits on memory, PIDs, time per case and batch, file size and scratch space | `test_docker.py` |
| The candidate floods output | bounded streams; the container is killed beyond the limit | `test_docker.py`, `test_protocol.py` |
| The candidate sends a verdict, corrupts the stream or forges its environment | the protocol has no verdict; the harness writes each frame again from its status, message and array; unknown frames and states are ignored or rejected | `test_protocol.py` |
| The candidate leaves processes behind | the harness kills every other process of the container after each case | `test_docker.py` |
| The candidate's folder contains a program called `docker` | only absolute folders of `PATH` are searched, and never the current one | `test_runners.py` |
| The candidate returns a pickle | NPY headers are checked, object arrays rejected, `allow_pickle=False` | `test_protocol.py` |
| The candidate changes the plan | read-only mount; the verifier uses its own copy | `test_docker.py` |
| No sandbox is available | `veriphys run` stops with exit code 3 | `test_cli.py` |
| YAML creates objects or expands without bound | safe loader with limits on size, depth, nodes and aliases | `test_parser.py` |
| An expression contains code | own tokenizer and parser; no `eval`, `exec` or `lambdify` | `test_expressions.py`, `test_planner_blindness.py` |
| A contract keeps VeriPhys busy | limits on exponents, solver evaluations, time steps, cases and total time | `test_qualification.py`, `test_semantics.py` |
| A limit is relaxed after the fact | the plan is compiled again and compared | `test_planner.py` |
| An archive contains paths, links, duplicates or bombs | a closed list of member names, stored members only, size limits, no extraction | `test_capsule.py` |
| A report hides a failure or adds a claim | the report is derived again from contract, plan and check records, every stored run must belong to a check, and replay compares each record | `test_capsule.py` |
| A report injects HTML or terminal commands | automatic escaping, no scripts, a restrictive content security policy; control characters are not printed | `test_html.py`, `test_cli.py` |
| A damaged file or a defect of VeriPhys looks like a `FAIL` | exit code 1 is used for verdicts only; unexpected errors return 3 | `test_cli.py` |
| Logs leak secrets | bounded logs, removal of text that looks like a credential | `test_protocol.py` |

## What is not prevented

- **Consistent forgery.** Capsules are not signed. Someone who rewrites a capsule completely can make it verify. Replay finds forged verdicts. Only a
  rerun of the candidate finds forged outputs. Nothing in the file can confirm the label of the candidate, dates, logs, statements about the runner, and
  the outcomes of mutation analysis and meta-assurance. `evidence verify` prints this list.
- **Capsules of other builds.** Their plan cannot be compiled again here, so `evidence verify` says `PARTLY VERIFIED` and returns 2.
- **A candidate made for the checks.** A program can contain the reference solution, or detect the sampled inputs and behave well only there. The frozen plan
  is mounted in the container, so a program can read which points are used. Sampling and search make this harder and not impossible. Read the source.
- **Misleading contracts and provenance.** VeriPhys checks consistency. It does not know whether recorded provenance is true.
- **Side channels.** Timing and shared hardware are not considered.
- **Secrets in unusual formats.** Log redaction recognises common patterns only. Do not put secrets into candidate programs.

## Reporting a problem

See [SECURITY.md](../../SECURITY.md).
