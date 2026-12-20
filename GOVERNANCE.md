# Governance

VeriPhys is a project of HayagrivAI Labs. The maintainer is [@alok-108](https://github.com/alok-108).

## Decisions

The maintainer decides after discussion in issues and pull requests. Decisions about architecture are recorded in [docs/adr](docs/adr/README.md). With one maintainer there is no
second approval. Contributors who have reviewed and contributed over some time can become maintainers.

## Scientific content

- A review record changes only with a named reviewer and a public link to the review. The maintainer does not mark own work as reviewed.
- Anyone can dispute a derivation, a limit or an expected outcome in an issue. A disputed case is marked in its limitations until the dispute is settled, and the discussion stays public.
- Errors in published results are corrected with a new corpus version. Old results are not rewritten.

## Releases

1. All checks pass on the commit, including the sandbox tests on Linux.
2. Both benchmark suites are run again, and [the results](docs/benchmarks/results.md) are updated.
3. The [release status](docs/release-status.md) lists every requirement that is not met.
4. Versions follow semantic versioning. A version without a pre-release suffix needs a completed domain review of every packaged case.
5. The upload follows [the steps for a release](docs/releasing.md).
