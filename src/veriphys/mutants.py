"""Explicit, reviewable oscillator fault models for the starter benchmark.

These are benchmark-level semantic mutants, not arbitrary source-code rewriting.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
from numpy.typing import NDArray

from veriphys.validators.ode import RHS

FloatArray = NDArray[np.float64]


def build_mutants() -> dict[str, RHS]:
    """Return known faulty variants of the damped oscillator RHS."""

    def rhs_with(acceleration: Callable[[float, float, dict[str, float]], float]) -> RHS:
        def candidate(t: float, y: FloatArray, p: dict[str, float]) -> FloatArray:
            x, velocity = y
            return np.asarray([velocity, acceleration(x, velocity, p)], dtype=np.float64)
        return candidate

    return {
        "flip_restoring_force_sign": rhs_with(
            lambda x, v, p: +(p["stiffness"] / p["mass"]) * x
            - (p["damping"] / p["mass"]) * v
        ),
        "omit_restoring_force": rhs_with(
            lambda x, v, p: -(p["damping"] / p["mass"]) * v
        ),
        "double_stiffness": rhs_with(
            lambda x, v, p: -2.0 * (p["stiffness"] / p["mass"]) * x
            - (p["damping"] / p["mass"]) * v
        ),
        "reverse_damping_sign": rhs_with(
            lambda x, v, p: -(p["stiffness"] / p["mass"]) * x
            + (p["damping"] / p["mass"]) * v
        ),
        "omit_damping": rhs_with(
            lambda x, v, p: -(p["stiffness"] / p["mass"]) * x
        ),
    }
