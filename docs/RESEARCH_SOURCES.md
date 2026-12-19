# Research and prior-art sources

Research snapshot: 19 December 2026. Scope: publicly accessible papers, project pages and repositories found during a targeted review. This is not a freedom-to-operate opinion or an exhaustive patent search.

## Direct scientific verification / testing prior art

- PhyFu, *A Fuzzer for Modern Physics Simulation Engines*: https://github.com/PhyFuzz/phyfu
- DETest, *A Testing Suite for Scientific Codes*: https://github.com/afqueiruga/detest
- Moju, *Physics Admissibility Auditing for ML Surrogates and Simulation Data*: https://github.com/IfimoAI/moju
- cfd-vv-suite: https://github.com/vvp-cfd/cfd-vv-suite
- ExactPack (Los Alamos): https://github.com/lanl/ExactPack
- MASA: https://github.com/manufactured-solutions/MASA
- SciMLBenchmarks: https://github.com/SciML/SciMLBenchmarks.jl
- PDEBench: https://github.com/pdebench/PDEBench

## Scientific software testing methods

- Stevens et al., *Model Assisted Refinement of Metamorphic Relations for Scientific Software*, ICSE 2025 NIER. DOI: https://doi.org/10.1109/ICSE-NIER66352.2025.00012
- *Metamorphic Testing on Scientific Programs for Solving Second-Order Elliptic Differential Equations*, 2024. DOI: https://doi.org/10.1002/stvr.1912
- *Exploratory Metamorphic Testing for Scientific Software*: https://pmc.ncbi.nlm.nih.gov/articles/PMC7252536/
- Roker & Kanewala, *Improving the Efficacy of Testing Scientific Software: Insights from Mutation Testing*, ICST Mutation 2024: https://conf.researchr.org/details/icst-2024/mutation-2024-papers/7/Improving-the-Efficacy-of-Testing-Scientific-Software-Insights-from-Mutation-Testing
- PBT-Bench, 2026: https://arxiv.org/abs/2605.15229

## AI-generated scientific code and research assurance

- Veritas (Chicago HAI): https://github.com/ChicagoHAI/veritas
- SciCoQA, ACL 2026: https://aclanthology.org/2026.acl-long.1795/
- SciCode-Verified, 2026: https://arxiv.org/abs/2608.04975
- SciIntegrity-Bench, 2026: https://arxiv.org/abs/2605.10246
- *Verification by Design for AI-Generated Scientific Software: A Controlled Experiment*, 2 Dec 2026: https://arxiv.org/abs/2612.04471
- *Software Engineering for AI-Driven Science*, 25 Oct 2026: https://arxiv.org/abs/2610.34573
- Lara: https://github.com/ARA-Labs/Lara
- ResearchAgentLab: https://github.com/hncpyj/research-agent-lab

## Existing Hayagriv AI Labs foundation

- SciProof: https://github.com/hayagrivai-labs/sciproof

SciProof already covers experiment capture, integrity, rerun comparisons, tolerance-aware numerical output comparison, evidence manifests, signatures, paper-number checks and a read-only MCP server. VeriPhys must not recreate those functions.

## Standards context

- ASME V&V 20-2009 (R2021), CFD and heat transfer: https://www.asme.org/codes-standards/find-codes-standards/standard-for-verification-and-validation-in-computational-fluid-dynamics-and-heat-transfer
- ASME V&V 10-2019 (R2025), computational solid mechanics: https://www.asme.org/codes-standards/find-codes-standards/standard-for-verification-and-validation-in-computational-solid-mechanics/2019

These standards inform terminology and methodology. VeriPhys does not claim compliance or certification.
