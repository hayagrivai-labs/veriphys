from veriphys.mutants import build_mutants
from veriphys.validators.ode import (
    OscillatorCase,
    damped_oscillator_rhs,
    metamorphic_scale_test,
    verify_oscillator,
)


def test_reference_oscillator_passes_analytical_and_energy_checks():
    report = verify_oscillator(damped_oscillator_rhs, OscillatorCase())
    assert report.status == "PASS"
    assert {c.check_id for c in report.checks} == {
        "ode.analytical_solution_error",
        "ode.damped_energy_nonincrease",
    }


def test_common_scaling_metamorphic_relation_passes_for_reference():
    result = metamorphic_scale_test(damped_oscillator_rhs)
    assert result.status == "PASS"


def test_seeded_physics_mutants_are_detected():
    results = [verify_oscillator(mutant) for mutant in build_mutants().values()]
    assert len(results) == 5
    assert all(report.status == "FAIL" for report in results)


def test_invalid_parameters_are_rejected():
    try:
        OscillatorCase(mass=0)
    except ValueError as exc:
        assert "mass and stiffness" in str(exc)
    else:
        raise AssertionError("invalid mass was accepted")
