# Examples

| File | Content |
|---|---|
| [contracts/logistic.yaml](contracts/logistic.yaml) | a contract for one nonlinear equation |
| [candidates/logistic_rk4.py](candidates/logistic_rk4.py) | a correct solver |
| [candidates/logistic_fixed_capacity.py](candidates/logistic_fixed_capacity.py) | a wrong solver that is perfect at the nominal inputs |
| [ci/veriphys.yml](ci/veriphys.yml) | a GitHub Actions workflow for your repository |

From the repository root:

```bash
veriphys runner build-image
veriphys run examples/contracts/logistic.yaml --candidate examples/candidates/logistic_rk4.py:solve --report good.html
veriphys run examples/contracts/logistic.yaml --candidate examples/candidates/logistic_fixed_capacity.py:solve --report bad.html
```

The first run gives `PASS`. The second gives `FAIL` with exit code 1, and the counterexample shows another capacity. CI runs both in the sandbox.

`veriphys benchmark list` names further contracts. `veriphys init DIR --template CASE` copies one of them.
