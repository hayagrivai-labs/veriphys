# Closed form of the damped oscillator

This page documents `veriphys.oracles.closed_form.damped_oscillator`. The derivation in the benchmark case is in
[`derivation.md`](../../src/veriphys/benchmarks/corpus/ode-core/damped-oscillator/derivation.md). No external reviewer
has checked either text.

## One formula for all regimes

For `m x'' + c x' + k x = 0` with `m, k > 0` and `c >= 0`, set `g = c / (2m)` and `w0^2 = k / m`. With

    C(t) = exp(-g t) cos(w t),    S(t) = exp(-g t) sin(w t) / w,    w^2 = w0^2 - g^2

the solution is

    x(t) = x0 C + (v0 + g x0) S
    v(t) = v0 C - (g v0 + w0^2 x0) S.

For `w^2 < 0` the cosine and sine become hyperbolic functions of `b = sqrt(g^2 - w0^2)`.

## Where a direct implementation loses digits

| Situation | Problem | What the code does |
|---|---|---|
| `w -> 0` | `sin(w t) / w` is 0/0 | `t sinc(w t / pi)`, which tends to `t` |
| overdamped, near critical | `sinh(b t) / b` is 0/0 | `-expm1(-2 b t) / (2 b)` |
| strong damping | `cosh` and `sinh` overflow while `exp(-g t)` underflows | only decaying exponentials appear |
| strong damping | the slow rate `g - b` cancels | it is written as `w0^2 / (g + b)` |

## How it is checked

- For every plan, VeriPhys inserts expression oracles into the declared equations and evaluates both sides with 50 digits.
- `tests/scientific/test_references.py` compares the function with the matrix exponential of the first-order system,
  computed by mpmath with 50 digits. It covers undamped, underdamped, critical, overdamped and stiff cases and two cases a
  few parts in 10^8 from critical. The largest accepted difference is 2e-13 of the component's size.
- The same file checks that the energy falls by the integral of `c v^2`.

The regime label calls `|c^2 - 4mk| <= 1e-9 * 4mk` critical. It is used in descriptions only. The formula does not branch
on the label.
