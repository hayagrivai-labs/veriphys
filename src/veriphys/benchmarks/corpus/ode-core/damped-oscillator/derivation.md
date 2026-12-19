# Damped harmonic oscillator: derivation and tolerances

Review status: **NOT_REVIEWED** (see `review.yaml`). This text was written by the project.

## Problem

`m x'' + c x' + k x = 0` with `m, k > 0`, `c >= 0`, `x(0) = x0`, `x'(0) = v0`. As a first-order
system: `x' = v`, `v' = -(c v + k x) / m`.

## Reference solution

The ansatz `exp(r t)` gives `m r^2 + c r + k = 0`. With `g = c / (2m)` and `w0^2 = k / m` the roots are
`r = -g +- sqrt(g^2 - w0^2)`. Let `s = w0^2 - g^2`.

Define `C(t)` and `S(t)` by

| regime | condition | `C(t)` | `S(t)` |
|---|---|---|---|
| underdamped | `s = w^2 > 0` | `e^(-gt) cos(wt)` | `e^(-gt) sin(wt) / w` |
| critical | `s = 0` | `e^(-gt)` | `t e^(-gt)` |
| overdamped | `s = -b^2 < 0` | `e^(-gt) cosh(bt)` | `e^(-gt) sinh(bt) / b` |

In every regime `C' = -g C - s S`, `S' = C - g S`, `C(0) = 1` and `S(0) = 0`. Therefore

    x(t) = x0 C + (v0 + g x0) S
    v(t) = v0 C - (g v0 + w0^2 x0) S.

Check: `x(0) = x0`, `v(0) = v0`. Differentiating the first line and inserting `C'` and `S'` gives
`x0 (-g C - s S) + (v0 + g x0)(C - g S) = v0 C - (s x0 + g v0 + g^2 x0) S`, which equals the second
line because `s + g^2 = w0^2`.

The implementation uses `sinc` near `w = 0` and writes `g - b` as `w0^2 / (g + b)`, so neither branch
loses digits near critical damping. `docs/scientific-methods/oscillator.md` has more detail.

## Properties

- `dE/dt = v (m v' + k x) = -c v^2 <= 0` for `E = m v^2 / 2 + k x^2 / 2`. This needs `c >= 0`, and the
  energy may stay constant, so the claim is "does not increase", not "decreases".
- Therefore `|x| <= sqrt(x0^2 + m v0^2 / k)` and `|v| <= sqrt(v0^2 + k x0^2 / m)`.
- Only `c / m` and `k / m` enter the equations, so scaling all three leaves the motion unchanged.

## Tolerances

Oscillating modes behave as in the undamped case: the relative error of RK4 at `h = 0.005 s` is at most
`9.3e-8` over 10 s.

The fastest decaying mode has a rate below `c / m = 8 / 0.5 = 16 /s`, so `r h = 0.08`. Its error relative
to the initial size is at most `exp(-1) * 0.08^4 / 120 = 1.3e-7`. Within one sample interval of 0.05 s the
error is at most about `4e-7 m/s` for a velocity of 2 m/s.

The declared limit for each component is `1e-6 + 1e-6 max|component|`, which is five to ten times these
bounds. Energy has twice the relative limit, and comparisons of two runs use twice the limit.

## Sampled regimes

The explicit cases cover zero damping, exactly critical damping (`c^2 = 4 m k`), a point just below it and
an overdamped point. Quasi-random and boundary points cover the rest of the declared box.
