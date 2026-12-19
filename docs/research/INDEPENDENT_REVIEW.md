# Independent review of the code

Date: 2026-12-19. Subject: commit `5f5896d`, before the first publication.

## Who reviewed what

The reviewer was a separate AI agent. It did not take part in the development and received the repository, the specification and the results of the first
evaluation, but not the developer's notes or reasoning. It worked in its own copy, wrote its own experiments and changed nothing in this repository.

This is a second look at code and documents. It is **not** a review by a domain expert. All benchmark records still say `NOT_REVIEWED`, and that blocks
[version 1.0.0](../release-status.md).

## Outcome

No critical finding, 5 high, 11 medium and 11 low. The reviewer advised against publishing the reviewed commit, and considered an alpha release defensible once
R1 to R5 and R16 were fixed, the other medium findings were fixed or disclosed, and the sandbox tests had passed in CI.

None of the findings was disputed. 25 were corrected in the code or the documents. R12 is disclosed and not changed, and R17 is corrected in part and otherwise disclosed.
No limit, seed, program or expected outcome of the benchmark corpus was changed.

## Findings

### High

| Nr. | Finding | Action | Regression test |
|---|---|---|---|
| R1 | A contract whose `output_units` differ in scale from the state unit was always refused, because VeriPhys judged its own solution in the wrong unit. | Model outputs are converted like those of a candidate. | `test_qualification.py` |
| R2 | An overall `PASS` was possible while a required claim was `FAIL`, through an optional obligation. | An obligation is required exactly when its claim is. Reports that contradict this are refused. | `test_semantics.py`, `test_capsule.py` |
| R3 | A `FAIL` found by search could be hidden: a forged report said that no search was requested, and both `verify` and `replay` agreed. | Every stored run must belong to a check, and replay searches in any case. | `test_capsule.py` |
| R4 | Damaged archives and frames written by a candidate could crash the verifier. The crash returned 1, the code for `FAIL`. A candidate could also replace the recorded environment. | Only uncompressed archives are read, and every reader error is handled. The harness writes each frame again. Unexpected errors return 3. | `test_protocol.py`, `test_cli.py` |
| R5 | On Windows, a `docker.bat` in the current folder was executed on the host. | Only absolute folders of `PATH` are searched, and never the current one. | `test_runners.py` |

### Medium

| Nr. | Finding | Action | Regression test |
|---|---|---|---|
| R6 | Claims that no output can contradict were accepted. | New checks of the contract, and each check must reject noise as large as the solution. | `test_semantics.py`, `test_qualification.py` |
| R7 | Many fields of a report could be changed without notice, for example claims, limitations and the assurance profile. | The report is derived again from contract, plan and check records. Replay compares every record. `evidence verify` lists what cannot be confirmed. | `test_capsule.py` |
| R8 | `evidence verify` said `VERIFIED` for a weakened plan from another build. | It says `PARTLY VERIFIED` and returns 2. | `test_capsule.py`, `test_cli.py` |
| R9 | Proxy settings of the Docker client, which can contain a password, would enter the container. | The proxy variables are set to empty values. | `test_runners.py`, `test_docker.py` |
| R10 | An engine with an unconfined seccomp profile, or without limits on swap or CPU time, was accepted. | Such engines are refused. | `test_runners.py` |
| R11 | A contract could keep VeriPhys busy without end, and `max_seconds` did not bound a run. | Closed forms are evaluated at points with 50 digits and no longer transformed symbolically. There are limits on exponents and solver evaluations, and the time is checked before every batch. | `test_qualification.py`, `test_runners.py` |
| R12 | A correct heat solver with more than second order cannot get a `PASS`. | Disclosed in [the method](../scientific-methods/heat-mms.md) and the [release status](../release-status.md). The contract was not changed after the evaluation. | none |
| R13 | A contract could pass validation and then abort during the search, and the report was lost. | The whole domain is checked against the limit on time steps. An error in one check is recorded in the report. | `test_semantics.py`, `test_engine.py` |
| R14 | Some malformed contracts and reports ended in a traceback with exit code 1. | They are refused with exit code 4. | `test_parser.py`, `test_cli.py` |
| R15 | Units were compared by dimension only, so an equation could be wrong by a factor of 1000. | The scale is compared as well. | `test_semantics.py`, `test_units.py` |
| R16 | A page that other pages link to was missing. | The results page exists, and CI checks links. | `scripts/check_docs.py` |

### Low

| Nr. | Finding | Action | Regression test |
|---|---|---|---|
| R17 | Very large finite output was undecided instead of a `FAIL`. | Fixed for the RMS norm. Overflow of a derived quantity stays undecided and is [documented](../scientific-methods/validators.md#the-limit). | `test_qualification.py` |
| R18 | A contract without varying inputs and with a required search could never pass. | Its plan contains no search. | `test_qualification.py` |
| R19 | A numerical solver could be declared as an analytical reference. | The kind of a built-in oracle is fixed. | `test_semantics.py` |
| R20 | A program that answers differently when asked again kept a `PASS` for repeatability. | A different answer in a confirming run is a violation. | `test_qualification.py` |
| R21 | Control sequences in contract text reached the terminal. | They are removed. | `test_cli.py` |
| R22 | Usage errors returned 2, the code for `INCONCLUSIVE`. | They return 64. | `test_cli.py` |
| R23 | Log redaction missed common forms of credentials. | More patterns. Redaction stays a precaution. | `test_protocol.py` |
| R24 | The published evaluation came from an earlier build. | The evaluation was repeated with the corrected code. | [results](../benchmarks/results.md) |
| R25 | A page said that the sandbox had been tested before any such run existed. | The wording was corrected, and the tests have since passed in CI. | none |
| R26 | Some tests could not show what their names say. | The sandbox tests are stricter, and the meta-assurance suite needs the expected cause of a detection. CI also tests the oldest allowed dependencies. | `test_docker.py`, `test_meta_suite.py` |
| R27 | In the example workflow, a pull request can weaken its own contract. | The [guide](../integrations/github-actions.md#who-may-change-the-contract) explains this and how to prevent it. | none |

## What the reviewer found sound

- 16 altered programs written for the review: each one that violates its contract got a `FAIL`. Seven correct programs with other methods passed.
- The closed form of the oscillator agreed with a 60-digit calculation to 4e-15 on the contract's domain.
- The corpus had not changed since its preregistration, and the published counts matched the result files.
- No way was found to weaken a plan with a supplemental file or to execute candidate code in the verifier.

These trials used reduced plans without search.

## Found after the review

The first CI run on Linux, with a real Docker Engine, showed more faults. They were corrected before the repository became public.

- A program that flooded its output could block the run, because VeriPhys stopped reading while it waited for the engine to stop the container.
- The DOP853 oracle interpolated between its steps. Its largest error on the oscillator was 5e-9, far below the limit of 1e-6 but 500 times larger than at the end of a step. It
  now ends a step at every sample.
- Worker processes were forked on Linux although threads can be active. They are now started as new processes on every system.
- The example contract for logistic growth asked for step sizes that do not divide the output interval of the convergence study. Its correct program therefore failed the optional claim
  about the order, while the verdict was still `PASS`. The contract was corrected, VeriPhys warns about such step sizes, and the test of the example now looks at every claim. No
  contract of the benchmark corpus was affected.

## What was not checked by the reviewer

- Anything inside a real container, the build of the image, and the workflows on GitHub. The review took place on Windows without Docker.
- The complete test suite, the complete benchmark and the slow tests.
- The exchange with SciProof, the packages, the hashes of the runner's dependencies and known vulnerabilities of dependencies.
- The corrections. The reviewer's experiments were repeated on the corrected code by the developer, and not by the reviewer.
