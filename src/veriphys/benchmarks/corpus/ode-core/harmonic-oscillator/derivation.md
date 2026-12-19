# Undamped harmonic oscillator: derivation and tolerances

Review status: **NOT_REVIEWED** (see `review.yaml`). This text was written by the project.

## Problem

`m x'' + k x = 0` with `m, k > 0`, `x(0) = x0`, `x'(0) = v0`. As a first-order system:
`x' = v`, `v' = -k x / m`.

## Reference solution

The ansatz `exp(r t)` gives `m r^2 + k = 0`, so `r = +-i w` with `w = sqrt(k/m)`. The real solution
that meets the initial data is

    x(t) = x0 cos(w t) + (v0 / w) sin(w t)
    v(t) = v0 cos(w t) - x0 w sin(w t).

Check: `x'(t) = v(t)`, `v'(t) = -w^2 x(t) = -k x / m`, `x(0) = x0`, `v(0) = v0`.

## Properties

- Energy `E = m v^2 / 2 + k x^2 / 2` has `dE/dt = v (m v' + k x) = 0`.
- Constant energy bounds the motion: `|x| <= sqrt(x0^2 + m v0^2 / k)` and
  `|v| <= sqrt(v0^2 + k x0^2 / m)`.
- Only the ratio `k / m` enters the equations, so scaling both leaves the motion unchanged.
- The system is linear and homogeneous, so scaling the initial state scales the solution.

## Tolerances

For `x' = v, v' = -w^2 x`, one RK4 step multiplies a mode by the degree-four Taylor polynomial of
`exp(i z)` with `z = w h`. The phase error per step is about `z^5 / 120` and the amplitude error about
`z^6 / 144`. After `t / h` steps the relative error is about `w t z^4 / 120`.

With the highest frequency `w = sqrt(10 / 0.5) = 4.47 /s`, `h = 0.005 s` and `t = 10 s` this is
`44.7 * 0.0224^4 / 120 = 9.3e-8`.

The declared limit for each component is `1e-6 + 1e-6 max|component|`, about ten times this bound.
Energy is quadratic in the state, so its relative limit is twice as large. Comparisons of two runs
use twice the limit. The initial state is an input, so its limit allows rounding only.

## Convergence

The refinement study uses steps 0.1 to 0.0125 s at `w = 1.63 /s`, where `w h` is at most 0.163. The
expected order is 4, with a range of [3.7, 4.5]. The claim is optional because it does not apply to
adaptive or closed-form programs.
