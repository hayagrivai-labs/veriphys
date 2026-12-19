"""Undamped oscillator with SciPy's adaptive DOP853."""

import numpy as np
from scipy.integrate import solve_ivp


def solve(*, parameters, initial_state, t_eval, config):
    ratio = parameters["stiffness"] / parameters["mass"]
    result = solve_ivp(
        lambda t, y: (y[1], -ratio * y[0]),
        (t_eval[0], t_eval[-1]),
        np.asarray(initial_state),
        t_eval=np.asarray(t_eval),
        method="DOP853",
        rtol=1e-10,
        atol=1e-12,
    )
    if not result.success:
        raise RuntimeError(result.message)
    return result.y
