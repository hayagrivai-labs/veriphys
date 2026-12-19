# Tutorial: judge a damped oscillator

You need Python 3.11 or newer. Steps 3 and 4 also need a Docker Engine that runs Linux containers.

## 1. Start from a working example

```bash
veriphys init oscillator
cd oscillator
veriphys contract validate contract.yaml
```

`contract.yaml` states the equation, the parameter ranges, the claims and the limits. `candidate.py` is an ordinary solver. The validation prints
informational lines such as "not reviewed". They are facts for the reader and not errors.

## 2. Freeze the plan

```bash
veriphys plan contract.yaml --out plan.json
```

The plan contains every check, input point and limit. It was made without any candidate. Keep it, or commit it, before you write or change the solver. VeriPhys
also solves the contract's own equations and checks that its limits accept that solution. If they do not, the contract is rejected.

## 3. Judge the candidate

```bash
veriphys runner build-image      # once
veriphys run contract.yaml --plan plan.json --candidate candidate.py:solve \
  --evidence run.vpe --report report.html
```

The exit code is 0 for `PASS`. The text lists one verdict per claim. `report.html` is a single file without scripts.

## 4. Break it

Open `candidate.py` and change the sign of the damping force. Run the last command again with another `--evidence` file. The result is now `FAIL`
with exit code 1. The report names the claims that are contradicted and shows a simple input at which each one fails.

```bash
veriphys evidence counterexamples broken.vpe --out points.json
veriphys run contract.yaml --candidate candidate.py:solve --supplemental points.json
```

This tests the same inputs again after you repair the program.

## 5. Pass the evidence on

```bash
veriphys evidence verify run.vpe
veriphys evidence replay run.vpe
veriphys evidence replay run.vpe --candidate candidate.py:solve
```

The first command checks that the file is complete. The second judges the stored outputs again. The third runs the program again and compares. A capsule
contains your program's outputs and the digest of its source, but not the source itself.

## Without Docker

`contract`, `plan`, `predictions`, `evidence`, `report`, `benchmark` and `meta` work without a sandbox. `veriphys run` stops with exit code 3. There is no option
to run a candidate unprotected. To judge numbers that your program produced elsewhere, see [supplied predictions](integrations/predictions.md).

## Write your own contract

Read the [contract reference](contracts/reference.md). Three rules help:

1. Derive each limit from an error estimate before you see results, and write the derivation into `rationale`.
2. Use at least two kinds of claim. A reference comparison finds most defects. It cannot find a mistake that the reference shares.
3. State what you did not test in `limitations` and in `problem.exclusions`.
