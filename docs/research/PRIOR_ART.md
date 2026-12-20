# Prior art

Checked on 2026-12-19. The arXiv entries were read through the arXiv API, and the repositories were checked for existence, licence and stated scope. This is a targeted scan. It
is not a systematic review, a patent search or a novelty opinion.

VeriPhys combines known methods. Manufactured solutions, metamorphic and mutation testing, reference solutions, property-based testing and provenance records all existed before it. Whether the combination
helps is an open question that this repository does not answer.

## Closest recent work

| Work | Overlap | Difference in scope |
|---|---|---|
| Twist et al., *Software Engineering for AI-Driven Science*, [arXiv:2610.34573](https://arxiv.org/abs/2610.34573), 2026-10-25 | describes the chain from intent to claim and where it breaks | VeriPhys covers the part from implementation to claim for two problem classes |
| Sion and April, *Who Verifies the Builder?*, [arXiv:2610.28667](https://arxiv.org/abs/2610.28667), 2026-10-16, code in `besionisrael/assure-harness` | plans checks from a specification before it looks at the implementation, uses a verification contract, seeded faults and a Docker sandbox | about software in general; a direct precedent for the two-pass design |
| Dearing et al., *LASSI-Verify*, [arXiv:2612.00686](https://arxiv.org/abs/2612.00686), 2026-12-01 | invariants, metamorphic relations, seeded witnesses, checks of the benchmark's own oracles | about translated parallel code, compared with its source program |
| Malica, *Verification by Design for AI-Generated Scientific Software*, [arXiv:2612.04471](https://arxiv.org/abs/2612.04471), 2026-12-02 | criteria fixed before the code; agreement depends on how independent the routes are | a controlled experiment on one physical problem |
| Hu et al., *SciCode-Verified*, [arXiv:2608.04975](https://arxiv.org/abs/2608.04975), 2026-08-05 | an expert audit of 65 benchmark problems found 263 defects, 192 of which reject correct solutions | shows why correct programs and reviews belong in a corpus; VeriPhys has had no expert review |
| George et al., *FloatLib*, [arXiv:2609.19352](https://arxiv.org/abs/2609.19352), v2 of 2026-12-04 | verified floating-point arithmetic | formal proof; VeriPhys only tests |

## Established tools

| Tool | What it offers |
|---|---|
| [MASA](https://github.com/manufactured-solutions/MASA) | manufactured solutions for many equations |
| [ExactPack](https://github.com/lanl/ExactPack) | exact solutions for code verification |
| [PhyFu](https://github.com/PhyFuzz/phyfu) | fuzzing of physics simulation engines |
| [Moju](https://github.com/IfimoAI/moju) | audits of physics admissibility for surrogates and simulation data |
| [cfd-vv-suite](https://github.com/vvp-cfd/cfd-vv-suite) | verification and validation cases for CFD |
| [PDEBench](https://github.com/pdebench/PDEBench), [SciMLBenchmarks](https://github.com/SciML/SciMLBenchmarks.jl) | data sets and solver comparisons |
| [Hypothesis](https://github.com/HypothesisWorks/hypothesis) | property-based testing with shrinking |
| [Veriphy](https://github.com/georgedouzas/veriphy) | checks the claims of research papers with the authors' scripts, unit checks and Lean; a different project with a similar name, on PyPI since 2026-10-12 |
| [SciProof](https://github.com/hayagrivai-labs/sciproof) | integrity and reproducibility records; see [the guide](../integrations/sciproof.md) |

No code or data from these projects is included. VeriPhys was not compared with them experimentally, so nothing here says that it is better.

## Methods

- P. J. Roache, *Code Verification by the Method of Manufactured Solutions*, J. Fluids Eng. 124 (2002), [doi:10.1115/1.1436090](https://doi.org/10.1115/1.1436090).
- R. G. Sargent, *Verification and validation of simulation models*, J. Simulation 7 (2013), [doi:10.1057/jos.2012.20](https://doi.org/10.1057/jos.2012.20).
- C. Moler and C. Van Loan, *Nineteen Dubious Ways to Compute the Exponential of a Matrix, Twenty-Five Years Later*, SIAM Review 45 (2003), [doi:10.1137/S00361445024180](https://doi.org/10.1137/S00361445024180).
- J. H. Halton, *On the efficiency of certain quasi-random sequences of points in evaluating multi-dimensional integrals*, Numer. Math. 2 (1960), [doi:10.1007/BF01386213](https://doi.org/10.1007/BF01386213).

Terms such as verification, validation and uncertainty follow common usage in standards like ASME V&V 10 and V&V 20 and NASA-STD-7009. VeriPhys does not claim conformance with any standard.

## Open questions

1. Does a plan that is frozen before the candidate is known find defects that the builder's own tests miss?
2. Does an explicit oracle graph help experts to notice common mistakes?
3. Does adaptive search find more than the fixed points? On corpus 1.0.0 it did not.
4. Do the meta-assurance controls generalise to defects that their authors did not think of?
