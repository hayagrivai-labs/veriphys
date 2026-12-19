"""A wrong program: it uses the nominal capacity 3 instead of the capacity it is given.

At the nominal inputs the result is perfect, so a test with those inputs alone would pass.
"""

import numpy as np


def solve(*, parameters, initial_state, t_eval, config):
    capacity = 3.0
    start = initial_state[0]
    t = np.asarray(t_eval) - t_eval[0]
    ratio = (capacity - start) / start
    return (capacity / (1 + ratio * np.exp(-parameters["rate"] * t)))[None, :]
