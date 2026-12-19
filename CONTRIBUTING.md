# Contributing

VeriPhys is open source under Apache-2.0. Contributions should improve scientific test quality, not merely increase the number of checks.

## Contribution requirements

- Include a small, runnable test case.
- State the scientific assumptions and domain of validity.
- Identify the source of the expected result: analytical, manufactured, independently implemented, experimental, or metamorphic.
- Document numerical tolerances and how they were selected.
- Include at least one negative test where an invalid implementation is detected.
- State known limitations and cases that should remain `INCONCLUSIVE`.
- Do not use an LLM-generated expected answer as the only oracle.

## Local checks

```bash
python -m pip install -e ".[dev]"
ruff check .
pytest -q
python -m veriphys demo --quiet
```

## Scientific review

Changes that add physical laws, invariants, metamorphic relations, reference solutions or defect mutations require review by a contributor with relevant domain expertise. Reviewers should challenge the assumptions and tolerance, not just the Python implementation.
