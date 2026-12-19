# VeriPhys: scope and prior-art positioning

Research snapshot: 2026-12-19. This document is a product-scoping note, not a claim of patentability or legal freedom to operate.

## What VeriPhys is

VeriPhys is an open-source, contract-driven assurance harness for scientific Python code and scientific-ML components. Its proposed differentiator is the measured combination of:

1. A versioned scientific contract (equations, units, parameter domain, assumptions, initial/boundary conditions, invariants, oracle and tolerances).
2. Deterministic analytical, numerical, dimensional and metamorphic checks generated or selected from that contract.
3. Domain-reviewed semantic mutations that test whether the checks can detect realistic scientific defects.
4. Explicit handling of oracle quality: test the reference solution, test the tolerance, and report when independent evidence is insufficient.
5. A portable report that can be captured by Hayagriv AI Labs' SciProof for integrity, rerun evidence and provenance.

An LLM may propose candidate tests or mutants, but it cannot assign the final verdict. Candidate rules must be validated against known-correct and known-defective cases and, where necessary, reviewed by a domain expert.

## Prior art to respect

- **SciProof (Hayagriv AI Labs):** experiment capture, integrity hashes, optional rerun, numerical output tolerances, PASS/FAIL/INCONCLUSIVE, claims, signatures, evidence bundles, MCP and paper-number checking. It explicitly does not establish scientific validity. VeriPhys must complement it rather than duplicate these features.
- **Moju (IfimoAI):** physics admissibility auditing for ML surrogates and simulation data; governing-law residuals, constitutive checks, JAX/PyTorch. Direct overlap in physics residual/admissibility checking.
- **PhyFu:** fuzzes physics simulation engines to detect silent logic errors in forward/backward simulation. Direct prior art in physics-simulation fuzzing.
- **DETest:** analytical/trusted reference solutions and convergence tests for differential-equation codes.
- **MARS (ICSE 2025):** model-assisted iterative refinement of metamorphic relations for scientific software, demonstrated on a high-performance chemistry library.
- **Metamorphic testing for elliptic PDE software (2024):** derives metamorphic relations from numerical models and applies them to second-order elliptic equation solvers.
- **Scientific-software mutation testing (ICST 2024):** empirically studies mutation testing to assess scientific software test-suite quality.
- **cfd-vv-suite, ExactPack, MASA:** CFD verification/validation cases, exact solutions and manufactured solutions.
- **Veritas, SciCoQA, Lara, ResearchAgentLab and SE4AI4Sci:** overlap with replication, paper/code alignment, claims/evidence argumentation, protocol-to-implementation fidelity, and broad scientific-assurance framing.
- **SciCode-Verified:** demonstrates that the benchmark/test oracle itself can contain scientifically consequential defects. VeriPhys should test oracle quality rather than trust expected outputs blindly.
- **PBT-Bench:** benchmarks agents deriving semantic properties and property-based tests from documentation; relevant prior art for invariant-driven test generation.

## What we must NOT claim

- Mutation testing for scientific software is not new.
- Metamorphic testing for scientific software is not new.
- Physics residual checking is not new.
- Reproducibility/provenance manifests are not new and are already covered by SciProof.
- Paper/code discrepancy detection and autonomous replication already have public research and tools.
- The combination of known methods alone does not establish research novelty.

## Product hypothesis to test

The immediate product hypothesis is that scientific-software developers lack a convenient, open-source workflow that binds a declared scientific contract to deterministic checks, evaluates those checks against a curated set of scientifically meaningful mutants, audits the quality of reference oracles/tolerances, and exports reproducible evidence through a tool such as SciProof.

This hypothesis requires head-to-head evaluation against Moju, PhyFu, DETest, MARS-style workflows, cfd-vv-suite and ordinary pytest/Hypothesis setups. The project should publish both successes and misses.
