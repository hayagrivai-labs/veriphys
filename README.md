# VeriPhys

**Open-source adversarial verification for scientific Python software.**

VeriPhys is an experimental assurance harness from **Hayagriv AI Labs**. It is designed to test scientific software against declared mathematical contracts, independent references, physical/numerical properties, and scientifically meaningful defect mutations.

> **Status: 0.1.0 starter.** This is a working prototype for one damped-oscillator benchmark, not a general-purpose certification system.

## Why VeriPhys exists

A scientific program can run, produce plausible plots and reproduce the same answer while still implementing the wrong equation. VeriPhys explores a stricter question: **do the tests actually detect scientifically meaningful errors in the implementation, and have the reference answers and tolerances themselves been checked?**

VeriPhys is designed to complement [SciProof](https://github.com/hayagrivai-labs/sciproof): SciProof records integrity, execution/reproducibility evidence and numeric output comparisons; VeriPhys adds domain-specific scientific tests. It does not duplicate SciProof's provenance layer.

## Quick start

```bash
python -m venv .venv
# Windows PowerShell: .venv\\Scripts\\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install -e ".[dev]"
veriphys demo --quiet
pytest -q
```

Expected demonstration summary:

```text
Baseline: PASS
Mutants detected: 5/5
Mutation score: 100.0%
```

The mutation score applies only to the five explicit, non-equivalent mutants in this one benchmark. It is not a general score for scientific correctness.

Write the full report:

```bash
veriphys demo --json reports/oscillator.json
```

## Current case

The starter uses the underdamped linear oscillator:

\[
 m\ddot{x}+c\dot{x}+kx=0.
\]

The reference solution is computed independently in closed form. The checks include maximum state error, non-increase of mechanical energy under non-negative viscous damping, and a metamorphic relation: scaling mass, stiffness and damping by the same positive factor must leave the trajectory unchanged.

The mutation suite includes a reversed restoring-force sign, omitted restoring force, doubled stiffness, reversed damping sign and omitted damping.

## What this project is — and is not

- It is a deterministic scientific testing harness.
- It is not a physics simulator, general theorem prover, automatic certification system or universal truth detector.
- It does not yet parse arbitrary source code or mutate arbitrary ASTs.
- It does not yet support PDE, quantum or CFD contracts.
- LLMs are not trusted to grade their own outputs. Future LLM-generated test proposals must be checked against independently validated cases.

## Relationship to SciProof

Use SciProof for experiment capture, hashes, environment information, opt-in reruns, evidence manifests, paper-number checking and integrity verification. VeriPhys generates scientific checks and reports. An integration can run VeriPhys under `sciproof capture -- ...` and preserve the resulting report as a declared output. Do not treat a SciProof `PASS` as scientific validity; its documentation explicitly distinguishes reproducibility from correctness.

## Licence

Apache-2.0. See `LICENSE`.

## Prior art

Read [`docs/COMPETITIVE_POSITIONING.md`](docs/COMPETITIVE_POSITIONING.md) before making novelty claims. Scientific mutation testing, metamorphic testing, physics fuzzing, reference-solution suites, physics residual auditing and paper/code verification all have prior art. The product hypothesis is their carefully scoped integration with contract-bound oracle assurance and measured mutation sensitivity—not the invention of those techniques.
