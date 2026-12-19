"""Heat equation with a manufactured source: method of lines with SciPy's LSODA."""

import numpy as np
from scipy.integrate import solve_ivp


def solve(*, parameters, x, t, config):
    alpha, length = parameters["diffusivity"], parameters["length"]
    amplitude, tau = parameters["amplitude"], parameters["decay_time"]
    count = len(x)
    inner = np.sin(np.pi * np.asarray(x[1:-1]) / length)
    weight = alpha * ((count - 1) / length) ** 2
    strength = amplitude * (alpha * (np.pi / length) ** 2 - 1 / tau)

    def rate(time, u):
        padded = np.concatenate(([0.0], u, [0.0]))
        laplacian = padded[2:] - 2 * u + padded[:-2]
        return weight * laplacian + strength * np.exp(-time / tau) * inner

    solution = solve_ivp(
        rate,
        (t[0], t[-1]),
        amplitude * inner,
        t_eval=np.asarray(t),
        method="LSODA",
        rtol=1e-9,
        atol=1e-11,
        lband=1,
        uband=1,
    )
    if not solution.success:
        raise RuntimeError(solution.message)
    result = np.zeros((len(t), count))
    result[:, 1:-1] = solution.y.T
    return result
