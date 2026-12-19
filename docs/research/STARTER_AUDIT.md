# Audit of the 0.1.0 starter

Date: 2026-12-19. Subject: the starter archive, imported unchanged as the first commit of this repository (`chore: import VeriPhys 0.1.0 starter baseline`).

## Baseline

| Check | Result |
|---|---|
| `pytest -q` | 4 passed |
| `veriphys demo --quiet` | exit code 0, 5 of 5 mutants detected |
| `ruff check .` | 15 errors |
| `mypy --strict` | 2 errors |

## Defects found by experiment

| Finding | Effect |
|---|---|
| A complex right-hand side was converted to real numbers without notice | a wrong program received `PASS` |
| NaN and infinity were accepted in every numeric field | limits could be meaningless |
| `mass=True` and `samples=401.5` were accepted | types were not checked |
| `max_abs_error=inf` was accepted | the mutant without damping received `PASS` |
| Both limits infinite | the mutant with doubled stiffness received `PASS` |
| A NaN or negative energy limit was accepted | the correct program was rejected |
| The default mass is 1.0 | a program that ignores the mass, or divides by it twice, received `PASS`; at mass 2 both fail |
| A zero initial state was accepted | a program with the wrong force sign received `PASS`, because nothing moves |
| The metamorphic check accepted a scale of 1 or an infinite limit | the check could not fail |
| Critical and overdamped motion | always `INCONCLUSIVE`, without a reference |
| `oscillator-contract.json` | no code read it |

## Structural gaps

- One hard-coded case, judged by one function. Claims, limits and checks were not data.
- The candidate was a Python function in the verifier's process.
- No plan existed, so nothing could show that the checks were fixed before the candidate was known.
- The closed-form reference was called independent without a record of what it depends on.
- The five mutants and the checks were written together and had no negative controls.
- There was no evidence file, no replay and no separation between `FAIL` and an infrastructure problem.

## Consequences

The scientific idea was kept: a closed-form oscillator, the energy condition, the scaling relation and the five defects are part of the corpus. The code was replaced,
because the missing parts concern every interface. Each finding in the first table has a regression test in `tests/`.
