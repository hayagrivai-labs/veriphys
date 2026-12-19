"""Damped oscillator with SciPy's adaptive DOP853."""

import numpy as np
from scipy.integrate import solve_ivp


def solve(*, parameters, initial_state, t_eval, config):
    matrix = np.array(
        [
            [0.0, 1.0],
            [
                -parameters["stiffness"] / parameters["mass"],
                -parameters["damping"] / parameters["mass"],
            ],
        ]
    )
    result = solve_ivp(
        lambda t, y: matrix @ y,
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
