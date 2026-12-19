# Security policy

## Supported versions

Only the latest commit on `main` receives fixes while the project is in its alpha stage.

## Report a vulnerability

Use [private vulnerability reporting](https://github.com/hayagrivai-labs/veriphys/security/advisories/new). Please do not open a public issue for a vulnerability. Include the version,
the steps and the effect. There is no bug bounty and no guaranteed response time.

## What counts

- a candidate that leaves the sandbox, reaches the network or reads host files;
- a candidate, contract, prediction file or capsule that runs code in the verifier process;
- a candidate that changes its verdict other than through its numeric outputs;
- a damaged or edited capsule that `veriphys evidence verify` accepts, except for the documented case of a complete, consistent forgery;
- script injection through a report.

Wrong verdicts without an attacker are ordinary bugs. Report them as issues.

## Know the limits

The Docker Engine, the container runtime and the kernel belong to the trusted computing base. Read the [threat model](docs/security/threat-model.md) before you run untrusted programs.
