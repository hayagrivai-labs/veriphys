# Canonical form, digests and versions

## Canonical JSON

Digests are SHA-256 over canonical JSON:

- UTF-8, object keys sorted by code point, no spaces;
- floats in Python's shortest round-trip form, negative zero written as `0.0`;
- no NaN or infinity;
- integers stay integers and floats stay floats: `1` and `1.0` are different, except where the schema declares a float field, which is then always written as a float.

This is not RFC 8785. Use the VeriPhys functions to compare digests.

## Contract digest

A contract is validated first, so omitted fields get their defaults, and then written in canonical form. Comments, formatting, key order and the choice between YAML and JSON do not change the digest.
Every change of a value does, including text such as a title or a rationale.

## Plan digest

The plan digest covers everything except its creation time. It contains the contract digest and a digest of the VeriPhys source files. A plan is therefore valid for one contract and one build.

## Versions

| Document | Version in this release |
|---|---|
| contract, plan, report, capsule, supplemental checks, benchmark files | `1.0` |
| candidate protocol | `veriphys.runner/1` |
| adapters | `veriphys.adapter.ode.v1`, `veriphys.adapter.pde1d.v1` |

A reader accepts only versions it knows. There are no older versions to migrate from. The starter prototype 0.1.0 had no contract format that any code read. When a version changes, this page will
describe the change and the release notes will name a migration path. A contract's own `metadata.version` belongs to its authors.
