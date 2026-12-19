# Heat equation with a manufactured solution: derivation and tolerances

Review status: **NOT_REVIEWED** (see `review.yaml`). This text was written by the project.

This case verifies code. It shows whether a program solves the stated equation, not whether the equation
describes a real material.

## Problem

`u_t = a u_xx + s(x, t)` on `0 <= x <= L`, `0 <= t <= 0.1 s`.

## Manufactured solution

Choose `u* = U exp(-t/T) sin(pi x / L)`. Then

    u*_t  = -u* / T
    u*_xx = -(pi/L)^2 u*
    s     = u*_t - a u*_xx = (a (pi/L)^2 - 1/T) u*.

Initial data: `u*(x, 0) = U sin(pi x / L)`. Boundary data: `u*(0, t) = u*(L, t) = 0`.
VeriPhys repeats this substitution with 40 digits for every plan.

## Mesh

41 nodes, `dx = L / 40`, and `dt` chosen so that `a dt / dx^2 <= 0.4`. The explicit scheme is stable
below 1/2.

## Error bound

For the explicit scheme with `a dt / dx^2 <= 1/2` the discrete maximum principle gives

    max|error| <= t_end * (dt/2 max|u_tt| + a dx^2/12 max|u_xxxx|).

With `|u_tt| <= U / T^2` and `|u_xxxx| <= U (pi/L)^4`, relative to `U`:

- time: `0.1 * 0.4 (L/40)^2 / (2 a T^2)`, at most `6.3e-4` (for `a = 0.5`, `L = 1.25`, `T = 0.25`);
- space: `0.1 * a pi^4 / (12 * 1600 L^2)`, at most `1.6e-3` (for `a = 2`, `L = 0.8`).

The two maxima occur at different parameters. The largest sum inside the domain is `1.7e-3`. The declared
limit is `4e-3`, a little over twice the bound. Backward Euler has the same bound; more accurate time
integration has only the second term.

## Residual

The check evaluates the equation at time midpoints. Forward Euler satisfies the equation at the old time
level, so its midpoint residual is about `dt/2 |u_tt| = dt U / (2 T^2)`. Relative to the sum of the term
magnitudes, at least `2 a (pi/L)^2 U`, this is at most `1.0e-3` (for `a = 0.5`, `L = 1.25`, `T = 0.25`). The
declared limit is `3e-3`.

## Convergence

With `dt` proportional to `dx^2`, both error terms are second order in `dx`. The range [1.8, 2.3] allows for
higher-order terms on the mesh with 11 nodes.

The errors of the explicit scheme have opposite signs in time and space and cancel when
`a^2 = 6 r L^4 / (pi^4 T^2)` with `r = 0.4`. At the nominal `L = 0.9 m` and `T = 0.5 s` this is
`a = 0.25 m^2/s`, far from the nominal `1.2 m^2/s`, so the refinement study is not affected. The explicit case
`error_cancellation` samples the neighbourhood of the cancellation, where a small error must not be taken
for a higher order.
