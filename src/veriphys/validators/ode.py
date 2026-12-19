"""Small ODE verification primitives with an analytical harmonic-oscillator oracle."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy.integrate import solve_ivp

from veriphys.models import CheckResult, VerificationReport

FloatArray = NDArray[np.float64]
RHS = Callable[[float, FloatArray, dict[str, float]], FloatArray]


@dataclass(frozen=True)
class OscillatorCase:
    """Contract for a linearly damped, one-dimensional oscillator."""

    case_id: str = "ode.damped_harmonic_oscillator.v1"
    mass: float = 1.0
    stiffness: float = 4.0
    damping: float = 0.2
    x0: float = 0.7
    v0: float = -0.15
    duration: float = 8.0
    samples: int = 401
    rtol: float = 1e-9
    atol: float = 1e-11
    max_abs_error: float = 2e-7
    max_relative_energy_increase: float = 2e-7

    def __post_init__(self) -> None:
        if self.mass <= 0 or self.stiffness <= 0:
            raise ValueError("mass and stiffness must be positive")
        if self.damping < 0:
            raise ValueError("damping must be non-negative")
        if self.duration <= 0 or self.samples < 3:
            raise ValueError("duration must be positive and samples must be >= 3")
        if self.rtol <= 0 or self.atol <= 0 or self.max_abs_error <= 0:
            raise ValueError("solver tolerances and error threshold must be positive")

    @property
    def params(self) -> dict[str, float]:
        return {"mass": self.mass, "stiffness": self.stiffness, "damping": self.damping}

    @property
    def times(self) -> FloatArray:
        return np.linspace(0.0, self.duration, self.samples, dtype=np.float64)


def damped_oscillator_rhs(_t: float, y: FloatArray, p: dict[str, float]) -> FloatArray:
    """Reference implementation of m*x'' + c*x' + k*x = 0."""
    x, velocity = y
    acceleration = -(p["stiffness"] / p["mass"]) * x
    acceleration -= (p["damping"] / p["mass"]) * velocity
    return np.asarray([velocity, acceleration], dtype=np.float64)


def analytic_damped_oscillator(case: OscillatorCase, times: FloatArray | None = None) -> FloatArray:
    """Closed-form underdamped solution; raises for critically/overdamped cases."""
    t = case.times if times is None else np.asarray(times, dtype=np.float64)
    gamma = case.damping / (2.0 * case.mass)
    omega0_sq = case.stiffness / case.mass
    omega_d_sq = omega0_sq - gamma**2
    if omega_d_sq <= 0:
        raise ValueError("analytic oracle currently supports underdamped cases only")
    omega_d = np.sqrt(omega_d_sq)
    a = case.x0
    b = (case.v0 + gamma * case.x0) / omega_d
    exp_term = np.exp(-gamma * t)
    cos_term = np.cos(omega_d * t)
    sin_term = np.sin(omega_d * t)
    x = exp_term * (a * cos_term + b * sin_term)
    v = exp_term * (
        -gamma * (a * cos_term + b * sin_term)
        - a * omega_d * sin_term
        + b * omega_d * cos_term
    )
    return np.vstack((x, v))


def integrate(
    rhs: RHS,
    case: OscillatorCase,
    *,
    rtol: float | None = None,
    atol: float | None = None,
) -> tuple[FloatArray, FloatArray]:
    """Run a candidate RHS through a controlled SciPy integration."""
    times = case.times
    try:
        result = solve_ivp(
            fun=lambda t, y: np.asarray(rhs(t, np.asarray(y, dtype=np.float64), case.params), dtype=np.float64),
            t_span=(0.0, case.duration),
            y0=np.asarray([case.x0, case.v0], dtype=np.float64),
            t_eval=times,
            method="DOP853",
            rtol=case.rtol if rtol is None else rtol,
            atol=case.atol if atol is None else atol,
        )
    except Exception as exc:  # the report records user-supplied model failures
        raise RuntimeError(f"candidate RHS raised {type(exc).__name__}: {exc}") from exc
    if not result.success or result.y.shape != (2, times.size):
        raise RuntimeError(f"integration failed: {result.message}")
    if not np.all(np.isfinite(result.y)):
        raise RuntimeError("integration produced NaN or infinite values")
    return times, np.asarray(result.y, dtype=np.float64)


def mechanical_energy(states: FloatArray, case: OscillatorCase) -> FloatArray:
    x, velocity = states
    return 0.5 * case.mass * velocity**2 + 0.5 * case.stiffness * x**2


def verify_oscillator(rhs: RHS, case: OscillatorCase | None = None) -> VerificationReport:
    """Check a candidate against an independent analytical oracle and a damping law."""
    case = case or OscillatorCase()
    report = VerificationReport(
        product="veriphys",
        version="0.1.0",
        case_id=case.case_id,
        limitations=[
            "Only the underdamped linear oscillator case is covered by this demonstration.",
            "The analytical oracle validates this mathematical case, not whether it models a real device.",
            "No source-code or AST mutation is performed; mutation examples are explicit benchmark mutants.",
        ],
    )
    try:
        times, states = integrate(rhs, case)
        expected = analytic_damped_oscillator(case, times)
        max_error = float(np.max(np.abs(states - expected)))
        report.add(
            CheckResult(
                check_id="ode.analytical_solution_error",
                status="PASS" if max_error <= case.max_abs_error else "FAIL",
                summary="Maximum state error against the closed-form oracle.",
                observed=max_error,
                threshold=case.max_abs_error,
                details={"norm": "max_abs", "components": ["position", "velocity"]},
            )
        )

        energy = mechanical_energy(states, case)
        energy_increase = float(max(0.0, np.max(np.diff(energy))))
        energy_scale = max(float(energy[0]), np.finfo(float).tiny)
        relative_increase = energy_increase / energy_scale
        report.add(
            CheckResult(
                check_id="ode.damped_energy_nonincrease",
                status=("PASS" if relative_increase <= case.max_relative_energy_increase else "FAIL"),
                summary="For non-negative viscous damping, mechanical energy must not increase materially.",
                observed=relative_increase,
                threshold=case.max_relative_energy_increase,
                details={"maximum_stepwise_energy_increase": energy_increase},
            )
        )
    except Exception as exc:
        report.add(
            CheckResult(
                check_id="ode.execution",
                status="INCONCLUSIVE",
                summary="The candidate could not be evaluated by this case.",
                details={"error": f"{type(exc).__name__}: {exc}"},
            )
        )
    return report


def metamorphic_scale_test(
    rhs: RHS,
    case: OscillatorCase | None = None,
    *,
    scale: float = 3.7,
    threshold: float = 3e-7,
) -> CheckResult:
    """Scale m, k and c together; the trajectory must remain unchanged.

    This relation follows because k/m and c/m remain unchanged. It detects only
    violations of this declared relation; it does not establish model correctness.
    """
    case = case or OscillatorCase()
    if scale <= 0:
        raise ValueError("scale must be positive")
    transformed = OscillatorCase(
        case_id=f"{case.case_id}.scaled",
        mass=case.mass * scale,
        stiffness=case.stiffness * scale,
        damping=case.damping * scale,
        x0=case.x0,
        v0=case.v0,
        duration=case.duration,
        samples=case.samples,
        rtol=case.rtol,
        atol=case.atol,
        max_abs_error=case.max_abs_error,
        max_relative_energy_increase=case.max_relative_energy_increase,
    )
    try:
        _, original = integrate(rhs, case)
        _, changed = integrate(rhs, transformed)
        error = float(np.max(np.abs(original - changed)))
        return CheckResult(
            check_id="metamorphic.mass_stiffness_damping_common_scale",
            status="PASS" if error <= threshold else "FAIL",
            summary="Scaling mass, stiffness and damping by the same factor should preserve the trajectory.",
            observed=error,
            threshold=threshold,
            details={"scale": scale, "relation": "m,k,c -> s*m,s*k,s*c"},
        )
    except Exception as exc:
        return CheckResult(
            check_id="metamorphic.mass_stiffness_damping_common_scale",
            status="INCONCLUSIVE",
            summary="Could not evaluate the metamorphic relation.",
            details={"error": f"{type(exc).__name__}: {exc}"},
        )
