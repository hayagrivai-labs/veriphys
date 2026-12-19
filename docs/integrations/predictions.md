# Supplied predictions

Some models cannot run in the sandbox, for example because they need a GPU or private weights. VeriPhys can judge their numbers without running them.

```bash
veriphys predictions export contract.yaml --out requests.json
# evaluate your model at every request and write predictions.npz
veriphys predictions judge contract.yaml predictions.npz --report report.html
```

`requests.json` contains one entry per case with `name`, `parameters`, the axes, the initial state for ODEs, `config` and the expected `shape`. The answer is an `.npz`
file with one real array per case under the same name:

```python
import json

import numpy as np

requests = json.load(open("requests.json"))["requests"]
np.savez("predictions.npz", **{item["name"]: my_model(item) for item in requests})
```

## Limits of this route

- Nothing shows how the numbers were made. The report marks them as supplied predictions, and the assurance profile cannot become high.
- Adaptive search is impossible, because it needs new evaluations. If the contract has `verification.search.required: true`, the result is at best
  `INCONCLUSIVE`. Set it to `false` in contracts for this route. The report still shows that the search was not run.
- Use `numpy.savez`. Files from `numpy.savez_compressed` are refused, because damaged or hostile compressed data is hard to handle safely.
- A missing array counts as not executed. A wrong shape or a value that is not finite counts as invalid output of the model.
