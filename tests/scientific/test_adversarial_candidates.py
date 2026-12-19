"""Wrong programs from the adversarial list, with the exact verdict and the reason for it."""

import pytest
from support import checks, contract_of, judge, statuses, variant

FORCE = "return -(damping * v + stiffness * x) / mass"
START = "x, v = initial_state"
END = "return output"
OSC, RK4 = "damped-oscillator", "rk4.py"
HEAT, FTCS = "heat-mms", "ftcs.py"

# name, case, base program, replacement, obligations that must fail, text that the report must give
CASES = [
    ("complex output", OSC, RK4, (END, "return output + 0j"),
     {"candidate.interface.conformance"}, "output is complex, but the contract is real-valued"),
    ("wrong shape", OSC, RK4, (END, "return output.T"),
     {"candidate.interface.conformance"}, "differs from the declared shape"),
    ("swapped variables", OSC, RK4, (END, "return output[::-1]"),
     {"oscillator.reference", "oscillator.initial"}, "error against the reference"),
    ("reversed force", OSC, RK4, (FORCE, "return (damping * v + stiffness * x) / mass"),
     {"oscillator.reference", "oscillator.residual", "oscillator.energy"},
     "violation of 'nonincreasing'"),
    ("missing force term", OSC, RK4, (FORCE, "return -(stiffness * x) / mass"),
     {"oscillator.reference", "oscillator.residual"}, "error against the reference"),
    ("negative damping", OSC, RK4, (FORCE, "return -(-damping * v + stiffness * x) / mass"),
     {"oscillator.reference", "oscillator.energy"}, "violation of 'nonincreasing'"),
    ("wrong unit scale", OSC, RK4, (END, "return output * 1000"),
     {"oscillator.reference", "oscillator.initial"}, "error at the initial time"),
    ("wrong initial condition", OSC, RK4, (START, "x, v = initial_state[0], 0.0"),
     {"oscillator.reference", "oscillator.initial"}, "error at the initial time: v"),
    ("non-finite interior value", OSC, RK4,
     (END, "output[1, len(t_eval) // 2] = np.inf\n    return output"),
     {"candidate.interface.conformance"}, "output is not finite at index (1, "),
    ("too coarse time step", OSC, RK4,
     ("steps = max(1, math.ceil(interval / max_step - 1e-9))", "steps = 1"),
     {"oscillator.reference"}, "error against the reference"),
    ("wrong boundary value", HEAT, FTCS, ("u[n + 1, -1] = 0.0", "u[n + 1, -1] = 0.1"),
     {"heat.boundary", "heat.reference"}, "boundary error: right boundary"),
    ("wrong mesh spacing", HEAT, FTCS,
     ("dx = length / (len(x) - 1)", "dx = length / len(x)"),
     {"heat.reference", "heat.residual"}, "error against the reference"),
    ("unstable time step", HEAT, FTCS, ("dt = t[n + 1] - t[n]", "dt = 1.6 * (t[n + 1] - t[n])"),
     {"heat.reference"}, "error against the reference"),
]  # fmt: skip


@pytest.mark.parametrize(
    ("case", "base", "change", "failing", "text"),
    [item[1:] for item in CASES],
    ids=[item[0].replace(" ", "-") for item in CASES],
)
def test_wrong_program(case, base, change, failing, text):
    result = judge(contract_of(case), variant(case, base, change))
    report = result.report
    assert report.overall_status == "FAIL"
    assert result.exit_code == 1
    found = {key for key, value in statuses(report).items() if value == "FAIL"}
    assert failing <= found
    summaries = [item.summary for item in report.checks if item.status == "FAIL"]
    assert any(text in item for item in summaries), summaries
    for item in report.checks:
        if item.status != "FAIL" or ".conformance." in item.check_id:
            continue
        assert item.observed is not None and item.allowed is not None
        assert item.observed > item.allowed
        assert item.worst_point is not None and item.request_digests
        assert item.counterexample is not None
        assert item.counterexample.second_run == "REPRODUCED"
        assert item.counterexample.candidate_digest == report.candidate.digest


def test_mass_error_is_found_although_it_is_invisible_at_unit_mass():
    """The starter accepted this program, because its only case had mass = 1."""
    source = variant(OSC, RK4, (FORCE, "return -(damping * v + stiffness * x)"))
    report = judge(contract_of(OSC), source).report
    assert statuses(report)["oscillator.inertia_scaling"] == "FAIL"
    example = checks(report)["oscillator.reference.fixed"].counterexample
    assert example is not None and example.point["parameters"]["mass"] != 1.0


def test_a_candidate_that_crashes_on_part_of_the_domain_fails():
    source = variant(OSC, RK4, (START, START + "\n    assert damping**2 < 4 * mass * stiffness"))
    report = judge(contract_of(OSC), source).report
    assert report.overall_status == "FAIL"
    assert statuses(report)["candidate.interface.conformance"] == "FAIL"
    summary = checks(report)["candidate.interface.conformance.all_requests"].summary
    assert "CANDIDATE_EXCEPTION" in summary and "AssertionError" in summary


def test_unrepeatable_output_fails():
    noise = "return output + 1e-10 * np.random.default_rng().random(output.shape)"
    report = judge(contract_of(OSC), variant(OSC, RK4, (END, noise))).report
    assert statuses(report)["candidate.interface.repeatability"] == "FAIL"
