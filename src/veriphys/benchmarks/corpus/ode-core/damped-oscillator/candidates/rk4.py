"""Damped oscillator with classical fourth-order Runge-Kutta and fixed substeps."""

import math

import numpy as np


def acceleration(x, v, mass, damping, stiffness):
    return -(damping * v + stiffness * x) / mass


def solve(*, parameters, initial_state, t_eval, config):
    mass = parameters["mass"]
    damping = parameters["damping"]
    stiffness = parameters["stiffness"]
    x, v = initial_state
    max_step = config["max_step"]
    output = np.empty((2, len(t_eval)))
    output[:, 0] = x, v
    for index in range(1, len(t_eval)):
        interval = t_eval[index] - t_eval[index - 1]
        steps = max(1, math.ceil(interval / max_step - 1e-9))
        h = interval / steps
        for _ in range(steps):
            x1 = v
            v1 = acceleration(x, v, mass, damping, stiffness)
            x2 = v + h / 2 * v1
            v2 = acceleration(x + h / 2 * x1, v + h / 2 * v1, mass, damping, stiffness)
            x3 = v + h / 2 * v2
            v3 = acceleration(x + h / 2 * x2, v + h / 2 * v2, mass, damping, stiffness)
            x4 = v + h * v3
            v4 = acceleration(x + h * x3, v + h * v3, mass, damping, stiffness)
            x = x + h / 6 * (x1 + 2 * x2 + 2 * x3 + x4)
            v = v + h / 6 * (v1 + 2 * v2 + 2 * v3 + v4)
        output[:, index] = x, v
    return output
