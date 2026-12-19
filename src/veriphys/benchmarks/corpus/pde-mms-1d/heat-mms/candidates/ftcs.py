"""Heat equation with a manufactured source: forward Euler in time, central in space (FTCS)."""

import numpy as np


def manufactured(x, t, length, amplitude, decay_time):
    return amplitude * np.exp(-t / decay_time) * np.sin(np.pi * x / length)


def source(x, t, diffusivity, length, amplitude, decay_time):
    factor = diffusivity * (np.pi / length) ** 2 - 1 / decay_time
    return factor * manufactured(x, t, length, amplitude, decay_time)


def solve(*, parameters, x, t, config):
    diffusivity = parameters["diffusivity"]
    length = parameters["length"]
    amplitude = parameters["amplitude"]
    decay_time = parameters["decay_time"]
    x = np.asarray(x)
    dx = length / (len(x) - 1)
    u = np.empty((len(t), len(x)))
    u[0] = manufactured(x, 0.0, length, amplitude, decay_time)
    u[0, 0] = u[0, -1] = 0.0
    for n in range(len(t) - 1):
        dt = t[n + 1] - t[n]
        curvature = (u[n, 2:] - 2 * u[n, 1:-1] + u[n, :-2]) / dx**2
        forcing = source(x[1:-1], t[n], diffusivity, length, amplitude, decay_time)
        u[n + 1, 1:-1] = u[n, 1:-1] + dt * (diffusivity * curvature + forcing)
        u[n + 1, 0] = 0.0
        u[n + 1, -1] = 0.0
    return u
