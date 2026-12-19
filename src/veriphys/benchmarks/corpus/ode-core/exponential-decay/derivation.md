# Exponential decay: derivation and tolerances

Review status: **NOT_REVIEWED** (see `review.yaml`). This text was written by the project.

## Problem

`dy/dt = -k y` with `y(0) = y0`, `k > 0`.

## Reference solution

Separating variables gives `dy / y = -k dt`. Integrating from 0 to `t` gives `ln(y / y0) = -k t`
and therefore

    y(t) = y0 exp(-k t).

Check: the derivative is `-k y0 exp(-k t) = -k y`, and `y(0) = y0`. VeriPhys repeats this
substitution with 40 digits for every plan (`oracle.closed_form.symbolic_residual`).

## Properties

- `dy/dt < 0` for `k > 0` and `y > 0`, so `y` never increases and stays below `y0`.
- The equation is linear, so scaling `y0` scales the solution.

## Tolerances

One RK4 step multiplies `y` by the Taylor polynomial of `exp(-kh)` of degree four. The relative
error per step is about `(kh)^5 / 120`, so after time `t` it is about `k t (kh)^4 / 120`. The error
relative to `y0` is `exp(-kt) k t (kh)^4 / 120`, which is largest at `kt = 1`.

With the largest rate `k = 3 /s` and `h = 0.01 s` this is `exp(-1) * 0.03^4 / 120 = 2.5e-9`.

The declared limit is `1e-8 mol/m^3 + 1e-7 max|y|`, about 40 times this bound. It also leaves room
for adaptive integrators that run at a relative tolerance of `1e-9` or better. All seeded defects
change the solution by at least `1e-5` relative at some sampled point.

Comparisons of two runs use twice the limit. The initial value is an input, so its limit allows
rounding only.

## Convergence

The refinement study uses steps 0.5, 0.25, 0.125 and 0.0625 s at `k = 0.7 /s`, where `kh` is at most
0.35. The expected order of RK4 is 4. The range [3.7, 4.5] allows for higher-order terms at the
coarsest step. The claim is optional because it does not apply to adaptive or closed-form programs.
