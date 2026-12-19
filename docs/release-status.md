# Release status of 1.0.0a1

This version is an alpha release. A version 1.0.0 needs everything in the first table. The [acceptance page](acceptance.md) names the evidence for all other criteria.

## Missing for 1.0.0

| Requirement | State |
|---|---|
| Independent review of every benchmark case: assumptions, derivation, limits, provenance and expected outcomes | Not done. All review records say `NOT_REVIEWED`. |
| Second maintainer, so that changes to scientific content get an approval from someone else | Not available. |

## Known limits of the implementation

- Two problem classes: initial value problems for ordinary differential equations, and 1-D diffusion with prescribed end values.
- Evidence capsules are not signed. A complete, consistent forgery is found only by running the candidate again.
- The sandbox tests pass in [CI](https://github.com/hayagrivai-labs/veriphys/actions/workflows/ci.yml), with Docker Engine on GitHub's Ubuntu runners. Docker Desktop, Podman and rootless engines were not tested.
- The sandbox image exists for x86-64 in CI. Other architectures were not tested.
- A correct heat solver with more than second order cannot get a `PASS` from the packaged case. See [the method](scientific-methods/heat-mms.md).
- If a finite output is so large that a derived quantity overflows, a claim about that quantity is `INCONCLUSIVE` and not `FAIL`.
- A claim about bounds may be so wide that no output violates it. Only a reviewer of the contract can notice this.
- Adaptive search found no defect in corpus 1.0.0 that the fixed points had missed. Its benefit is not shown.
- The corpus is public and was written by the authors of the checks. There is no held-out evaluation and no comparison with other tools.
- Peak memory and CPU time of candidates are limited but not reported.
- The package is not on PyPI.

The [independent review](research/INDEPENDENT_REVIEW.md) of the code was made by a separate AI agent. It is not a review by a domain expert.

## Planned

- Signed capsules, if key management can be made safe for users.
- More than one spatial dimension and other boundary conditions.
- A held-out case collection maintained by reviewers.
