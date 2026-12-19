# Contract reference

A contract states what is claimed, for which inputs, to which accuracy and how it is checked. It is a YAML or JSON document. The JSON Schema is
[`schemas/contract.json`](../../src/veriphys/schemas/contract.json) and can be printed with `veriphys schema contract`. Complete examples are the
[packaged cases](../../src/veriphys/benchmarks/corpus/).

```bash
veriphys init my-project                        # copy a working example
veriphys contract validate my-project/contract.yaml
```

## Sections

| Section | Content |
|---|---|
| `metadata` | id, title, version, authors, description, review state |
| `problem` | variables, parameters with units and ranges, equations, assumptions, exclusions, initial or boundary data, grid |
| `claims` | statements with a predicate, a scope and a `required` flag |
| `obligations` | optional; by default each claim becomes one obligation |
| `oracles` | references with their provenance |
| `oracle_relationships` | optional assertions about pairs of oracles, which are checked |
| `verification` | tolerances with rationales, sampling, search, budgets, runner limits, seed |
| `candidate` | the interface: adapter, callable, output units, configuration |
| `limitations` | at least one sentence |

The location of a candidate is never part of a contract.

A document may be at most 1 MB. Hand-written YAML tags such as `!!int`, duplicate keys, more than 32 uses of aliases and several documents in one file are refused.

An entry in `obligations` can choose another tolerance for a claim. It is required exactly when its claim is. To state optional evidence, write an optional claim.

## Problems that can be described

- `domain: ode`. Initial value problems with named states. `derivatives` gives one expression per state. Several coupled, nonlinear and time-dependent equations are
  possible.
- `domain: pde`, `form: diffusion_1d`. `u_t = a u_xx + s(x, t)` on an interval with prescribed end values.

Anything else is outside this release.

## Expressions

Numbers, declared symbols, `pi`, `+ - * /`, parentheses, `**` with a numeric exponent, and `sin cos tan sinh cosh tanh exp log sqrt abs`. Expressions are parsed by
VeriPhys and are never evaluated as Python. The product of nested exponents may not exceed 64.

## Units

Every expression must have the dimension that its place requires, and also its scale. With `x` in mm, the equation `x' = v` needs `v` in mm/s. With `v` in m/s it would
be wrong by a factor of 1000, so it is refused. A number in an expression carries no unit. An unknown unit is written `unknown`. It leads to a warning and to no check.

## Candidate interface

ODE, `veriphys.adapter.ode.v1`:

```python
def solve(*, parameters, initial_state, t_eval, config):
    """Return a real array of shape (number of states, number of times)."""
```

PDE, `veriphys.adapter.pde1d.v1`:

```python
def solve(*, parameters, x, t, config):
    """Return a real array of shape (number of times, number of nodes)."""
```

`parameters` is a dictionary by parameter name. States follow the order of `problem.variables`. `config` contains the values from `candidate.config`. A refinement check changes the
entry named by its `step_key`. Outputs are converted from `output_units`. Complex numbers, wrong shapes and values that are not finite are failures and are never repaired.

## Predicates

| `kind` | Fields | Tolerance |
|---|---|---|
| `reference_agreement` | `oracle` (analytical or manufactured) | yes |
| `differential_agreement` | `oracle` (numerical) | yes |
| `residual_bound` | none | yes |
| `invariant` (ODE) | `quantity`, `unit`, `relation`: `constant`, `nonincreasing`, `nondecreasing` | yes |
| `initial_condition` | none | yes |
| `boundary_condition` (PDE) | none | yes |
| `metamorphic_relation` (ODE) | `constants`, `parameters`, `initial_conditions`, `expected` | yes |
| `stability_or_domain` | `bounds` by state | yes |
| `parameter_sensitivity` | `oracle`, `relative_step` | yes |
| `convergence_order` | `oracle`, `levels`, `expected`, `minimum`, `maximum`, `step_key` (ODE) | no |
| `dimensional_consistency` | none | no |

For an ODE, `convergence_order` runs the program at 11 equally spaced times from `start` to `stop`. Choose step sizes that divide this interval. With an interval of 0.6 and a step of 0.4, a
program that ends a step at each output time really uses 0.3, and the observed order is wrong although the program is correct. VeriPhys prints the warning `claim.levels_uneven`.

## Tolerances

```yaml
tolerances:
  decay.reference:
    absolute: 1.0e-8
    relative: 1.0e-7
    norm: max
    rationale: The a-priori error of RK4 at step 0.01 is below 3e-9 relative; see derivation.md.
```

The limit is `absolute + relative * norm(reference)` for each component. The absolute part has the unit of the compared quantity. Derive limits from an error estimate before you look at results.
A limit of zero and a relative limit of 1 or more are rejected. So is a limit that accepts errors as large as the solution; see
[qualification](../scientific-methods/validators.md#contract-qualification).

## Claims that cannot fail

VeriPhys refuses a claim that no output can contradict: an invariant that contains no state, a relation that changes no input, or a contract whose only required claim is about
its own units.

## Domains

The ranges of the parameters must lie inside the domain of every built-in oracle. Times must be far enough apart to be different 64-bit numbers. For `diffusion_1d`, no combination
of declared values may need more than 20000 time steps.

## Conditions

`applicability.conditions` restricts a claim to part of the parameter domain, for example energy decay to non-negative damping. Points outside are excluded from that claim and counted in the report.

## Review

`review: {status: NOT_REVIEWED}` is the honest default. `REVIEWED` needs a name and a reference. VeriPhys records the statement and cannot check it. No contract in this repository is marked as
reviewed.
