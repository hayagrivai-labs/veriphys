"""Exponential decay from its closed form."""

import math

import numpy as np


def solve(*, parameters, initial_state, t_eval, config):
    rate = parameters["rate"]
    start = t_eval[0]
    return np.array([[initial_state[0] * math.exp(-rate * (t - start)) for t in t_eval]])
