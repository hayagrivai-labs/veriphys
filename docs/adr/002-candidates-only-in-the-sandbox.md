# ADR-002: Candidate code runs only in the Docker sandbox

Status: accepted, 2026-12-19

## Context

A candidate is arbitrary Python. Importing it is already execution. A child process on the host has the
user's files, network and credentials, so it is not a sandbox.

## Decision

- `DockerRunner` is the only backend that executes a program VeriPhys does not ship. Without a usable
  Docker Engine `veriphys run` stops with exit code 3. There is no option to continue without it.
- Source, inputs and plan are read-only mounts. Results come back over standard output as length-prefixed
  JSON and NPZ frames. The container has no writable path that the host reads.
- Benchmark programs that ship with the package may run in a child process. That runner compares the
  digest of the program with the packaged manifest, refuses anything else, and labels its results
  "NOT SANDBOXED".

## Consequences

- Users without Docker can still validate contracts, freeze plans, read evidence, run the packaged
  benchmarks and judge supplied predictions.
- The container runtime and the kernel belong to the trusted computing base.
- Candidates that need more than NumPy and SciPy need an image built for them. See
  [the sandbox documentation](../security/sandbox.md).

Code: `runners/docker.py`, `runners/harness.py`, `runners/local.py`. Tests: `tests/security/test_docker.py`,
`tests/unit/test_runners.py`.
