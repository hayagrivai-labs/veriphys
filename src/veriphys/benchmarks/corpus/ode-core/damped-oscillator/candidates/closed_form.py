"""Damped oscillator from its closed form, with one branch per damping regime."""

import numpy as np


def solve(*, parameters, initial_state, t_eval, config):
    mass = parameters["mass"]
    damping = parameters["damping"]
    stiffness = parameters["stiffness"]
    x0, v0 = initial_state
    t = np.asarray(t_eval) - t_eval[0]
    gamma = damping / (2 * mass)
    discriminant = damping**2 - 4 * mass * stiffness
    scale = 4 * mass * stiffness
    if abs(discriminant) <= 1e-7 * scale:
        b = v0 + gamma * x0
        decay = np.exp(-gamma * t)
        return np.array([decay * (x0 + b * t), decay * (b - gamma * (x0 + b * t))])
    if discriminant < 0:
        omega = np.sqrt(-discriminant) / (2 * mass)
        b = (v0 + gamma * x0) / omega
        decay = np.exp(-gamma * t)
        cosine, sine = np.cos(omega * t), np.sin(omega * t)
        x = decay * (x0 * cosine + b * sine)
        v = decay * ((b * omega - gamma * x0) * cosine - (x0 * omega + gamma * b) * sine)
        return np.array([x, v])
    root = np.sqrt(discriminant)
    fast = -(damping + root) / (2 * mass)
    slow = stiffness / (mass * fast)
    a = (v0 - fast * x0) / (slow - fast)
    b = (slow * x0 - v0) / (slow - fast)
    return np.array(
        [
            a * np.exp(slow * t) + b * np.exp(fast * t),
            a * slow * np.exp(slow * t) + b * fast * np.exp(fast * t),
        ]
    )
