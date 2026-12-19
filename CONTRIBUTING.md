# Contributing

Contributions are welcome under the Apache License 2.0. For a larger change, open an issue first.

## Setup

```bash
python -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
```

## Checks

```bash
ruff format --check .
ruff check .
mypy
python scripts/generate.py --check
python scripts/check_docs.py
pytest -n auto -m "not slow"
pytest -m slow                    # whole benchmark suites
```

The sandbox tests need a Docker Engine with Linux containers:

```bash
veriphys runner build-image
VERIPHYS_REQUIRE_DOCKER=1 pytest -m docker
```

Without Docker they are skipped, and the skip is shown. CI runs them on Linux.

## Rules

- A pull request that changes behaviour contains a test that fails without the change.
- Do not relax a limit, drop a mutant or change an expected outcome to make a test pass. Such changes need a new corpus version and a reason. See the
  [benchmark protocol](docs/benchmarks/protocol.md).
- The planner must not receive a candidate, its outputs or its tests.
- Nothing may import or evaluate candidate code in the verifier process.
- Numbers from a language model are not an oracle.
- Do not copy code or data from other projects without a compatible licence and an entry in `NOTICE`.
- If you used an AI tool for a substantial part, say so in the pull request. You are responsible for the content.

## A new benchmark case

Open a *benchmark proposal* issue first. A case needs a contract, a derivation of the reference and of every limit, two correct programs with different methods, seeded defects with
expected outcomes, limitations and a licence. Fix the expectations in a commit before the first evaluation.

## Scientific review

We are looking for reviewers of the existing cases. No case has been reviewed by a domain expert so far. A review examines assumptions, derivation, limits, provenance and expected
outcomes. To record one, open a pull request that fills in `review.yaml` with your name and links to your review.
