# Extensions

`veriphys.plugins` contains the interfaces and a list of everything that is active:

```python
from veriphys.plugins import active_plugins

for item in active_plugins():
    print(item.kind, item.id, item.version, item.domains, item.budget)
```

Every entry has an id, a version, its domains and schema versions, whether it is deterministic, its requirements, its known dependencies and what limits its use of resources.

| Interface | Purpose | How to add one |
|---|---|---|
| `OracleProvider` | a reference solution and its known dependencies | `register_oracle`; contracts name it as `{type: builtin, name: ...}` |
| `MutationOperator` | a family of defects in the contract's model | `register_operator` |
| `Validator` | a predicate | `register_validator`, for a claim kind and domain that has none yet |
| `SearchStrategy` | chooses further points and simplifies violations | pass it to `PlanExecutor` |
| `RunnerBackend` | executes requests | pass it to `assure` |
| `EvidenceExporter` | writes a report in another format | call it with a report |
| `CandidateAdapter` | turns points into requests | needs a problem type in the contract schema, so it is a change to VeriPhys |

## Rules

- VeriPhys never searches for plugins. Your own Python code imports and registers them. The command line has no option for this.
- A plugin runs in the verifier process with full rights. It is part of the trusted computing base. Never register something from a candidate's folder.
- Names cannot be taken over.
- A plan lists the registered oracles and validators. Everyone who verifies the plan or a capsule with the same VeriPhys build needs the same registrations.
- Mutation analysis uses one process if a plugin was registered, because new processes would not know it.
- The list of claim kinds is closed in contract schema 1.0.

## Example: an oracle

```python
import numpy as np

from veriphys.contracts.models import Bounds
from veriphys.plugins import OracleProvider, register_oracle


def decay(problem, request):
    t = np.asarray(request.axis("t"))
    return request.initial_state[0] * np.exp(-request.parameters["rate"] * (t - t[0]))[None, :]


register_oracle(
    OracleProvider(
        name="example.decay",
        version="1.0.0",
        domain="ode",
        summary="Closed form of exponential decay.",
        evaluate=decay,
        known={"equations": ("textbook:decay",), "libraries": ("numpy",)},
        kind="analytical",
        parameters={"rate": Bounds(gt=0)},
    )
)
```

- Dimensions that `known` leaves out count as unknown, and the oracle graph then cannot call the route independent.
- `kind` is `analytical`, `manufactured` or `numerical`. A contract must repeat it, so a numerical solver cannot be presented as a reference solution.
- `parameters` names the parameters that the function reads, with the values for which it is defined. A contract whose ranges go beyond them is refused.
