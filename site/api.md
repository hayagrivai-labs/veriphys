# Python interface

```python
import veriphys

contract = veriphys.load_contract("contract.yaml")
plan = veriphys.create_plan(contract)
result = veriphys.run_assurance(contract, plan, "candidate.py:solve", evidence_path="run.vpe")
print(result.report.overall_status)
```

`run_assurance` needs the Docker sandbox. Everything else works without it.

```{eval-rst}
.. automodule:: veriphys.sdk
   :no-members:

Contracts and plans
-------------------

.. autofunction:: veriphys.sdk.load_contract
.. autofunction:: veriphys.sdk.validate_contract
.. autofunction:: veriphys.sdk.contract_digest
.. autofunction:: veriphys.sdk.create_plan
.. autofunction:: veriphys.sdk.load_plan
.. autofunction:: veriphys.sdk.qualify
.. autofunction:: veriphys.sdk.require_qualified

Runs and evidence
-----------------

.. autofunction:: veriphys.sdk.run_assurance
.. autofunction:: veriphys.sdk.verify_capsule
.. autofunction:: veriphys.sdk.replay_capsule
.. autofunction:: veriphys.sdk.render_html
```
