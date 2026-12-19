"""Exponential decay with SciPy's adaptive RK45."""

import numpy as np
from scipy.integrate import solve_ivp


def solve(*, parameters, initial_state, t_eval, config):
    rate = parameters["rate"]
    result = solve_ivp(
        lambda t, y: -rate * y,
        (t_eval[0], t_eval[-1]),
        np.asarray(initial_state),
        t_eval=np.asarray(t_eval),
        method="RK45",
        rtol=1e-10,
        atol=1e-12,
    )
    if not result.success:
        raise RuntimeError(result.message)
    return result.y
