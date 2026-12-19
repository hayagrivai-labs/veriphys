# GitHub Actions

[`examples/ci/veriphys.yml`](../../examples/ci/veriphys.yml) is a complete workflow. Copy it to `.github/workflows/` and adapt the paths.

It validates the contract, freezes the plan, builds the sandbox image, runs the candidate and uploads the evidence. GitHub's Ubuntu runners have a Docker Engine. The
Windows and macOS runners have no engine for Linux containers, so `veriphys run` stops there with exit code 3. There is no fallback.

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
- Take the contract from the base branch, as the comment in the example shows. A pull request that changes it then needs a second step.
- Compare the contract digest that `veriphys contract validate` prints with a value kept outside the repository.

## Security

- The workflow has the permission `contents: read` only, and the candidate does not receive the job's environment.
- Actions are pinned to commit SHAs.
- Do not use `pull_request_target` with code from forks.
- The candidate shares the kernel of the runner. GitHub's hosted runners are discarded after each job. A self-hosted runner is not, so do not use one for untrusted
  contributions.
