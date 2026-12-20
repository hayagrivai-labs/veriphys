# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [1.0.0a1] - 2026-12-20

First public version. It is an alpha release. The [release status](docs/release-status.md) lists what is missing for 1.0.0.

### Added

- Contracts in YAML or JSON for initial value problems and 1-D diffusion, with units, domains, limits with rationales and oracle provenance.
- Frozen verification plans that are made without a candidate, and a check that they accept an accurate solution and reject noise.
- Eleven kinds of claims, adaptive search and simplified counterexamples.
- A Docker sandbox for candidate programs. There is no unprotected alternative.
- Supplied predictions for models that cannot run in the sandbox.
- Mutation analysis of the contract's model and a meta-assurance suite for the verifier.
- Evidence capsules with verification and replay, JSON reports and static HTML reports.
- Benchmark corpus 1.0.0 with 12 correct and 66 seeded programs.
- A Python interface, a command line, JSON Schemas, a GitHub Action and an example for SciProof.
- A website with the documentation and two example reports.
- A package on PyPI. A workflow uploads it without a stored password or token.

### Changed

- Everything in the 0.1.0 starter was replaced. Its `veriphys demo` command and its Python functions no longer exist. See the [audit](docs/research/STARTER_AUDIT.md).
