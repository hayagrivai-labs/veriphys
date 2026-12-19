"""Exponential decay with classical fourth-order Runge-Kutta and fixed substeps."""

import math

import numpy as np


def solve(*, parameters, initial_state, t_eval, config):
    rate = parameters["rate"]
    y = initial_state[0]
    max_step = config["max_step"]
    output = np.empty((1, len(t_eval)))
    output[0, 0] = y
    for index in range(1, len(t_eval)):
        interval = t_eval[index] - t_eval[index - 1]
        steps = max(1, math.ceil(interval / max_step - 1e-9))
        h = interval / steps
        for _ in range(steps):
            k1 = -rate * y
            k2 = -rate * (y + h / 2 * k1)
            k3 = -rate * (y + h / 2 * k2)
            k4 = -rate * (y + h * k3)
            y = y + h / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
        output[0, index] = y
    return output
