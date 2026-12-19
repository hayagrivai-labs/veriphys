# SciProof

[SciProof](https://github.com/hayagrivai-labs/sciproof) records which files a command read and wrote. VeriPhys judges scientific claims. They exchange files. Neither package needs the other.

Install them in separate environments, or in one. This example was run with `sciproof` 0.8.0 from PyPI.

## Record a VeriPhys run

```bash
sciproof capture --name decay \
  --input contract.yaml --input plan.json --input candidate.py \
  --output run.vpe \
  -- veriphys run contract.yaml --plan plan.json --candidate candidate.py:solve --evidence run.vpe
```

SciProof stores the exit code of the command. A `FAIL` of VeriPhys has exit code 1, and SciProof writes its record in that case too.

## Record the verdict as a claim

```bash
sciproof capture --name decay-report \
  --input run.vpe --output report.json \
  --claim report.json '$.overall_status == "PASS"' \
  -- veriphys report run.vpe --format json --out report.json
sciproof verify decay-report.sciproof.json
```

If somebody edits `report.json` afterwards, `sciproof verify` reports `FAIL` for the file and refuses to judge the claim.

## What each record shows

| Question | Answered by |
|---|---|
| Which files did the run read and write, and are they unchanged? | SciProof |
| Is the verdict consistent with the stored checks and outputs? | `veriphys evidence verify`, `veriphys evidence replay` |
| Do the outputs satisfy the stated claims at the tested points? | the VeriPhys report |
| Is the program scientifically valid in general? | neither |

A capsule contains its creation time and measured durations, so a new run gives a file with another checksum. Do not use `sciproof verify --rerun` to compare capsules byte by byte. Use `veriphys evidence replay --candidate`.

The test `tests/integration/test_sciproof.py` runs this exchange when SciProof is installed. CI installs it.
