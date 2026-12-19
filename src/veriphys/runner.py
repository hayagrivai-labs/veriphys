"""Run a small reference case and measure whether its checks detect seeded mutants."""

from __future__ import annotations

from typing import Any

from veriphys.models import VerificationReport
from veriphys.mutants import build_mutants
from veriphys.validators.ode import OscillatorCase, damped_oscillator_rhs, metamorphic_scale_test, verify_oscillator


def run_demo() -> dict[str, Any]:
    case = OscillatorCase()
    baseline = verify_oscillator(damped_oscillator_rhs, case)
    baseline.add(metamorphic_scale_test(damped_oscillator_rhs, case))

    mutation_results: dict[str, dict[str, Any]] = {}
    killed = 0
    for name, mutant in build_mutants().items():
        result = verify_oscillator(mutant, case)
        detected = result.status == "FAIL"
        killed += int(detected)
        mutation_results[name] = {"detected": detected, "report": result.to_dict()}

    total = len(mutation_results)
    return {
        "schema": "veriphys.demo",
        "schema_version": "0.1",
        "baseline": baseline.to_dict(),
        "mutation_testing": {
            "mutants_total": total,
            "mutants_detected": killed,
            "mutation_score": killed / total if total else None,
            "mutants": mutation_results,
            "warning": (
                "This score applies only to these hand-written, non-equivalent benchmark mutants. "
                "It is not a general measure of scientific correctness or arbitrary source-code coverage."
            ),
        },
    }
