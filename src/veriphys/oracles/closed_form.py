"""Package-owned closed-form solutions. Derivations are in docs/scientific-methods/oscillator.md."""

from __future__ import annotations

import numpy as np

from veriphys.runners.protocol import FloatArray

CRITICAL_BAND = 1e-9


def damping_regime(mass: float, damping: float, stiffness: float) -> str:
    """Classify by ``c**2 - 4*m*k`` relative to ``4*m*k``; a narrow band counts as critical."""
    relative = (damping * damping - 4 * mass * stiffness) / (4 * mass * stiffness)
    if abs(relative) <= CRITICAL_BAND:
        return "critical"
    return "underdamped" if relative < 0 else "overdamped"


def damped_oscillator(
    t: FloatArray, mass: float, damping: float, stiffness: float, x0: float, v0: float
) -> FloatArray:
    """Solve ``m*x'' + c*x' + k*x = 0`` for ``m, k > 0`` and ``c >= 0`` in every regime.

    With ``g = c/(2m)`` and ``w2 = k/m``, both components are combinations of
    ``C = exp(-g*t)*cos(w*t)`` and ``S = exp(-g*t)*sin(w*t)/w`` where ``w**2 = w2 - g**2``:
    ``x = x0*C + (v0 + g*x0)*S`` and ``v = v0*C - (g*v0 + w2*x0)*S``. For ``w**2 < 0`` the
    hyperbolic forms are used. ``S`` is written so that it tends smoothly to ``t*exp(-g*t)`` at
    critical damping, and so that nothing overflows for strong damping.
    """
    if not (mass > 0 and stiffness > 0 and damping >= 0):
        raise ValueError("the closed form needs mass > 0, stiffness > 0 and damping >= 0")
    time = np.asarray(t, dtype=np.float64)
    g = damping / (2 * mass)
    w2 = stiffness / mass
    squared = w2 - g * g
    if squared >= 0:
        w = float(np.sqrt(squared))
        decay = np.exp(-g * time)
        c = decay * np.cos(w * time)
        s = decay * time * np.sinc(w * time / np.pi)
    else:
        b = float(np.sqrt(-squared))
        slow = np.exp(-w2 / (g + b) * time)  # exponent g - b, written without cancellation
        c = slow * 0.5 * (1 + np.exp(-2 * b * time))
        s = slow * -np.expm1(-2 * b * time) / (2 * b)
    return np.vstack((x0 * c + (v0 + g * x0) * s, v0 * c - (g * v0 + w2 * x0) * s))
