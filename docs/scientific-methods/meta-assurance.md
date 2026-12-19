# Meta-assurance: testing the verifier

A verifier that always says `PASS` would also accept every correct program. The meta-assurance suite therefore puts known defects into
VeriPhys and checks that its own controls notice them.

| Level | What is broken | Example |
|---|---|---|
| M1 | validators and verdict rules | the comparison is inverted, limits are a billion times too large, one passing check is enough |
| M2 | oracles | a wrong formula, a wrong damping branch, a false independence claim |
| M3 | contracts and frozen plans | a check is removed, a tolerance is changed after freezing |
| M4 | reports and capsules | a failure is hidden, a file is replaced, an archive contains a path outside itself |

Run it with `veriphys meta`. It uses the packaged cases and not your contract. A normal `veriphys run` includes it.

## Result for this release

97 of 97 listed defects are detected. The list was written by the authors of the checks, so this is a regression test and not an
estimate of reliability.

The suite was not complete from the start. Its first run detected 89 of 90. A residual validator that ignored the last component passed
all its controls, because the existing wrong trajectory also disturbed the first component. A control that changes only the acceleration was
added. The expected outcome was not changed.

The [independent review](../research/INDEPENDENT_REVIEW.md) then found defects of VeriPhys that no listed defect resembled, and noticed that the
suite counted any error as a detection. Seven defects were added from its findings, and a detection now needs the expected cause.

## Known blind spots

These defects are part of the suite with the expectation that they are **not** detected:

1. An oracle author invents metadata that hides a common origin. The graph can only use what is recorded.
2. Someone replaces the outputs, the report and all checksums of a capsule consistently. Only a rerun of the candidate finds this.
