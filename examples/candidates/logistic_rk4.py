"""Logistic growth with classical fourth-order Runge-Kutta and fixed substeps."""

import math

import numpy as np


def growth(n, rate, capacity):
    return rate * n * (1 - n / capacity)


def solve(*, parameters, initial_state, t_eval, config):
    rate, capacity = parameters["rate"], parameters["capacity"]
    n = initial_state[0]
    output = np.empty((1, len(t_eval)))
    output[0, 0] = n
    for index in range(1, len(t_eval)):
        interval = t_eval[index] - t_eval[index - 1]
        steps = max(1, math.ceil(interval / config["max_step"] - 1e-9))
        h = interval / steps
        for _ in range(steps):
            k1 = growth(n, rate, capacity)
            k2 = growth(n + h / 2 * k1, rate, capacity)
            k3 = growth(n + h / 2 * k2, rate, capacity)
            k4 = growth(n + h * k3, rate, capacity)
            n += h / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
        output[0, index] = n
    return output
