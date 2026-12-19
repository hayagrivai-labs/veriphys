# Command line

`veriphys COMMAND --help` lists every option. All commands work offline except `runner build-image`.

| Command | What it does |
|---|---|
| `init [DIR] [--template CASE]` | copies a working contract and candidate |
| `contract validate CONTRACT [--json]` | reports problems in a contract |
| `plan CONTRACT --out PLAN` | freezes a verification plan; there is no option for a candidate |
| `run CONTRACT --candidate SPEC` | runs the candidate in the Docker sandbox and judges it |
| `predictions export CONTRACT --out FILE` | lists the inputs at which a model must be evaluated |
| `predictions judge CONTRACT FILE.npz` | judges numbers that a model produced elsewhere |
| `evidence inspect CAPSULE [--json]` | shows what a capsule contains |
| `evidence verify CAPSULE` | checks checksums, schemas and cross-references, and derives the verdicts from the checks again |
| `evidence replay CAPSULE [--candidate SPEC]` | judges the stored outputs again, or runs the candidate again |
| `evidence counterexamples CAPSULE --out FILE` | exports failing inputs as a supplemental file |
| `report SOURCE --format html\|json --out FILE` | renders the report of a capsule or of a report file |
| `benchmark list` | lists the packaged suites |
| `benchmark run SUITE [--case C] [--jobs N] [--out FILE]` | evaluates a suite against its preregistered outcomes |
| `benchmark run SUITE --case C --candidate SPEC` | judges your program against a packaged contract |
| `meta [--out FILE]` | puts defects into the verifier and counts detections |
| `runner build-image` | builds the pinned sandbox image |
| `schema NAME` | prints a JSON Schema: `contract`, `plan`, `report`, `supplemental`, `benchmark_result` |
| `doctor [--json]` | checks the installation and the sandbox |

## Candidates

`SPEC` is `file.py:function` for a single file or `directory:module:function` for a folder of modules. The whole file or folder is copied
into the sandbox and determines the candidate digest. The verifier process never imports it.

## Options of `run` and `predictions judge`

| Option | Effect |
|---|---|
| `--plan PLAN` | uses a plan that was frozen earlier; it must match the contract and this release |
| `--evidence FILE.vpe` | writes an evidence capsule |
| `--report FILE.html` | writes the HTML report |
| `--supplemental FILE` | tests extra points; they can add failures and cannot remove checks |
| `--no-mutation`, `--no-meta` | skips these analyses; the report says so |
| `--jobs N` | processes for mutation analysis |
| `--image DIGEST` (`run` only) | another runner image |

## Exit codes

| Code | Meaning |
|---|---|
| 0 | `PASS`: every required claim passed its checks |
| 1 | `FAIL`: a required claim is contradicted |
| 2 | `INCONCLUSIVE` or `NOT_RUN`: no decision was possible |
| 3 | infrastructure error, for example no sandbox |
| 4 | invalid contract, plan or report |
| 5 | the evidence is damaged or does not replay |
| 64 | the command line is wrong |

`benchmark run` and `meta` return 1 if an outcome differs from the recorded expectation. `contract validate`, `evidence verify` and `report`
return 0 when the document is sound, whatever verdict it contains. `evidence verify` returns 2 and prints `PARTLY VERIFIED` for a capsule of
another VeriPhys build: its checksums and links are in order, but this build cannot derive its plan and verdicts. An unexpected error inside
VeriPhys returns 3 and never 1.
