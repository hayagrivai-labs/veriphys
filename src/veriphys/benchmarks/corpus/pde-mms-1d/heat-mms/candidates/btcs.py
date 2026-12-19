"""Heat equation with a manufactured source: backward Euler in time, central in space (BTCS)."""

import math

import numpy as np
from scipy.linalg import solve_banded


def solve(*, parameters, x, t, config):
    alpha, length = parameters["diffusivity"], parameters["length"]
    amplitude, tau = parameters["amplitude"], parameters["decay_time"]
    count = len(x)
    shape = np.sin(np.pi * np.asarray(x[1:-1]) / length)
    strength = amplitude * (alpha * (math.pi / length) ** 2 - 1 / tau)
    result = np.zeros((len(t), count))
    result[0, 1:-1] = amplitude * shape
    for n in range(1, len(t)):
        dt = t[n] - t[n - 1]
        r = alpha * dt * (count - 1) ** 2 / length**2
        bands = np.empty((3, count - 2))
        bands[0], bands[1], bands[2] = -r, 1 + 2 * r, -r
        rhs = result[n - 1, 1:-1] + dt * strength * math.exp(-t[n] / tau) * shape
        result[n, 1:-1] = solve_banded((1, 1), bands, rhs)
    return result
