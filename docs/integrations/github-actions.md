# GitHub Actions

```yaml
- uses: hayagrivai-labs/veriphys/action@v1.0.0a1
  with:
    contract: contract.yaml
    candidate: candidate.py:solve
```

The action installs VeriPhys in its own environment, validates the contract, freezes the plan, builds the sandbox image, runs the candidate, writes a summary to the job page and
uploads the evidence. [`examples/ci/veriphys.yml`](../../examples/ci/veriphys.yml) is a complete workflow. Copy it to `.github/workflows/` and adapt the paths.

It needs a Linux runner with a Docker Engine, such as GitHub's Ubuntu runners, and Python 3.11 or newer. On other runners it stops with exit code 3. There is no fallback.

| Input | Meaning |
|---|---|
| `contract` | path of the contract |
| `candidate` | the program, for example `solver.py:solve` |
| `contract-digest` | expected digest of the contract; the job stops if it differs |
| `artifact` | name of the uploaded artifact, by default `veriphys-evidence`; empty for no upload |
| `install` | what `pip` installs, by default the version of the action |

| Output | Meaning |
|---|---|
| `verdict` | `PASS`, `FAIL`, `INCONCLUSIVE`, `NOT_RUN` or `ERROR` |
| `evidence`, `report` | paths of the capsule and of the HTML report |

## What the job does with each result

| Exit code | Result | Job |
|---|---|---|
| 0 | `PASS` | succeeds |
| 1 | `FAIL` | fails |
| 2 | `INCONCLUSIVE` or `NOT_RUN` | fails; an undecided claim is not a pass |
| 3, 4, 5 | infrastructure, document or evidence problem | fails |

The evidence is uploaded in every case, because it is most useful after a failure. If you decide to tolerate `INCONCLUSIVE`, do that in the workflow. The
verdict in the report stays unchanged.

## Who may change the contract

A pull request can change the contract together with the program. If it widens a limit or drops a claim, the job stays green, because the plan is frozen from the
contract that the pull request brings along. Use at least one of these measures:

- Require a review for the contract file, for example with `CODEOWNERS` and a branch protection rule.
- Take the contract from the base branch: check that branch out with `actions/checkout` and `path: base`, and judge by `base/contract.yaml`.
- Give the action the expected `contract-digest`, and keep the value in a repository variable. `veriphys contract validate` prints it.

## Security

- The workflow has the permission `contents: read` only, and the candidate does not receive the job's environment.
- Actions are pinned to commit SHAs.
- Do not use `pull_request_target` with code from forks.
- The candidate shares the kernel of the runner. GitHub's hosted runners are discarded after each job. A self-hosted runner is not, so do not use one for untrusted
  contributions.
