"""Undamped oscillator from its closed form."""

import numpy as np


def solve(*, parameters, initial_state, t_eval, config):
    omega = np.sqrt(parameters["stiffness"] / parameters["mass"])
    x0, v0 = initial_state
    t = np.asarray(t_eval) - t_eval[0]
    x = x0 * np.cos(omega * t) + v0 / omega * np.sin(omega * t)
    v = v0 * np.cos(omega * t) - x0 * omega * np.sin(omega * t)
    return np.array([x, v])
