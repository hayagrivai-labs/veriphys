# ADR-008: Licences

Status: accepted, 2026-12-19

## Decision

- The software is licensed under Apache-2.0.
- Each benchmark case names its licence and origin in `benchmark.yaml`. All cases in corpus 1.0.0 are original work under
  Apache-2.0 and contain no third-party code or data.
- A case from elsewhere needs a compatible licence, an attribution in its `benchmark.yaml` and an entry in `NOTICE`.

## Consequences

- Related projects are cited and not copied. See [prior art](../research/PRIOR_ART.md).
