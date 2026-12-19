# Search, counterexamples and mutation analysis

## Sampling

The fixed points are the nominal point, the contract's explicit cases, points with one input at a limit of its range, corners and
a rotated Halton sequence. All are computed from the contract and its seed and are written into the plan.

## Search

After the fixed checks, the search spends a separate budget on each obligation that can be searched. The first round samples the
whole domain. Later rounds put most cases near the points with the largest error-to-limit ratio. This ratio steers the budget. It
is not a probability.

If no input can vary, the fixed points already cover the domain, and the plan contains no search.

A search that finds nothing gives `PASS` for the search check with the text "no violation found in N further cases; this is not a
proof". On corpus 1.0.0 the search found no defect that the fixed points had missed. See [the results](../benchmarks/results.md).

## Counterexamples

A violating point is simplified by moving inputs to their nominal values, halving distances and rounding. The result is the
simplest point found and not a proven minimum. Then the same inputs run again in a new process.

| `second_run` | Meaning | Status of the check |
|---|---|---|
| `REPRODUCED` | the violation occurred again | `FAIL` |
| `NOT_REPRODUCED` | it did not occur again | `INCONCLUSIVE`; the claim `candidate.interface` fails, because the program is not repeatable |
| `NOT_EXECUTED` | the budget was used up, or the outputs came from a file | `FAIL`, stated in the report |

`veriphys evidence counterexamples run.vpe --out points.json` exports the points. `veriphys run ... --supplemental points.json` tests
them again.

## Mutation analysis

`veriphys run` also applies the frozen checks to defective versions of the contract's model: a term with the wrong sign, a missing or
doubled term, a parameter that is ignored or squared, wrong initial values, a shifted or scaled output, coarse integration and
similar changes. The number of detected defects describes the checks. It says nothing about the candidate, and it is not a
probability.

A change is compared with the original at 24 random points with 40 digits. If it changes nothing there, it is reported as
`EQUIVALENT_CANDIDATE` and left out of the score.
