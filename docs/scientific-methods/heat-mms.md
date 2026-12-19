# The method of manufactured solutions for the heat equation

The case [`pde-mms-1d/heat-mms`](../../src/veriphys/benchmarks/corpus/pde-mms-1d/heat-mms/derivation.md) checks solvers for
`u_t = a u_xx + s(x, t)` on an interval with fixed end values.

## Idea

Choose a smooth function `u*`, insert it into the equation and use what is left over as the source term `s`. Then `u*` solves
the resulting problem exactly, although it does not come from any experiment. A program that solves the equation correctly
must approach `u*` at the rate of its discretisation.

## What it shows and what it does not

It shows whether a program solves the stated equation with the stated accuracy. This is code verification. It does not show
that the heat equation with these parameters describes a real object. That would be physical validation and needs measurements.

## Observed order

The refinement check uses 11, 21, 41 and 81 nodes with a time step proportional to the square of the mesh width. The observed
order is the least-squares slope of `log(error)` over `log(dx)`.

- An order below the declared minimum is a `FAIL`.
- An order above the declared maximum is `INCONCLUSIVE`, because errors that cancel can look like fast convergence.
- If errors reach rounding level, or do not react to refinement, the result is `INCONCLUSIVE`.

The check assumes that the meshes are in the asymptotic range. The derivation estimates the error terms and names the
parameters where errors in space and time cancel.
