# Validators and how a verdict is reached

A validator turns an input point into requests for the candidate and turns the returned arrays into one measurement. It cannot
run anything itself. Fixed checks, search and replay use the same validators.

| Predicate | Validator | What is compared |
|---|---|---|
| `reference_agreement` | `reference.trajectory` | output and a closed-form or manufactured solution |
| `differential_agreement` | `differential.trajectory` | output and a separate numerical solution |
| `residual_bound` (ODE) | `residual.flow_defect` | each sample and the previous one propagated by the equations |
| `residual_bound` (PDE) | `residual.diffusion_midpoint` | the discretised equation at time midpoints |
| `invariant` | `invariant.quantity` | a declared quantity and its running minimum, maximum or first value |
| `initial_condition` | `conditions.initial` | the first time level and the initial data |
| `boundary_condition` | `conditions.boundary` | both end nodes and the boundary data |
| `convergence_order` | `convergence.refinement` | the observed and the declared order |
| `metamorphic_relation` | `metamorphic.transform` | two runs with related inputs |
| `stability_or_domain` | `stability.bounds` | the magnitude and a declared bound |
| `parameter_sensitivity` | `sensitivity.input_response` | the change of the output and of the reference |
| `dimensional_consistency` | `dimensional.contract` | dimensions in the contract, not in the program |

Every plan also contains two checks that no contract can switch off. `candidate.interface.conformance` requires a real, finite
array of the declared shape for every request. `candidate.interface.repeatability` requires bit-identical output for a repeated
request.

## The limit

For each component, `error <= absolute + relative * norm(reference)` with the maximum or RMS norm. Components are never combined,
because they can have different units. The report names the component closest to, or furthest beyond, its limit. Values that are
not finite never give a `PASS`.

A finite output can be so large that a derived quantity overflows, for example an energy computed from a velocity of 1e200. Such a point is
`INCONCLUSIVE` for this claim. Claims about the output itself, such as the comparison with a reference, still fail.

## Points that cannot show anything

If the reference is zero at every sample, almost any wrong program agrees with it. Such points are marked uninformative. A check
without an informative point is `INCONCLUSIVE`.

## Contract qualification

Before a candidate is judged, VeriPhys solves the contract's own equations and applies the fixed checks to that solution. It also
inserts closed forms into the equations and evaluates them with 50 digits. A contract that rejects its own solution is invalid. This catches
wrong formulas, false conservation laws and limits that no program can meet.

The opposite fault is a check that nothing can fail. VeriPhys therefore adds random errors as large as the solution itself and applies the
checks again. A check that still passes, for example because its limit is far too wide, makes the contract invalid. Bounds on the magnitude are
left out of this test, because they may be wide on purpose.

Qualification has limits. It uses DOP853, so it shares that method with the `ode.numerical.dop853` oracle. It does not cover the
convergence claim, because a reference solution has no step size to refine. It cannot notice that the equations are the wrong
equations for the question.
