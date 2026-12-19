"""Trusted numerical solvers of the contract's own equations.

They are used as numerical oracles, to check a contract against itself, and to realise model-level
mutants. They share the contract's equations by construction, which the oracle graph records.
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
from scipy.integrate import DOP853
from scipy.linalg import expm, solve_banded

from veriphys.contracts.expressions import Node, compile_expression
from veriphys.errors import ContractError
from veriphys.problems.ode import OdeSystem, Rhs
from veriphys.problems.pde import DiffusionProblem
from veriphys.runners.protocol import ExecutionRequest, FloatArray

# Enough for every packaged case many times over. A stiff problem, for which an explicit method is
# the wrong tool, reaches it within seconds.
MAX_EVALUATIONS = 200_000


class SolverFailure(ArithmeticError):
    """A trusted solver could not produce a finite solution."""


def solve_ode_dop853(
    system: OdeSystem,
    request: ExecutionRequest,
    derivatives: Mapping[str, Node] | None = None,
    initial_state: tuple[float, ...] | None = None,
    *,
    rtol: float = 1e-12,
    atol: float = 1e-13,
) -> FloatArray:
    """Integrate with SciPy's DOP853 at tight tolerances, ending a step at every sample.

    The usual ``t_eval`` would interpolate between steps. The error control does not cover that,
    and the error between steps can be hundreds of times larger than at their ends.
    """
    times = np.asarray(request.axis("t"))
    rate = system.rhs(system.environment(request), derivatives)
    start = request.initial_state if initial_state is None else initial_state
    used = 0

    def function(t: float, y: FloatArray) -> list[float]:
        nonlocal used
        used += 1
        if used > MAX_EVALUATIONS:
            raise SolverFailure(
                f"DOP853 needs more than {MAX_EVALUATIONS} evaluations; the problem may be stiff"
            )
        return rate(t, y)

    values = np.empty(request.shape)
    values[:, 0] = start
    step = None  # the first interval chooses its own step, and later ones continue with it
    with np.errstate(all="ignore"):
        for index in range(1, times.size):
            begin, end = times[index - 1], times[index]
            solver = DOP853(
                function,
                begin,
                values[:, index - 1],
                end,
                rtol=rtol,
                atol=atol,
                first_step=None if step is None else min(step, end - begin),
            )
            while solver.status == "running":
                message = solver.step()
            if solver.status != "finished" or not np.isfinite(solver.y).all():
                raise SolverFailure(f"DOP853 did not complete: {message or 'not finite'}")
            values[:, index] = solver.y
            step = solver.h_abs
    return values


def solve_ode_matrix_exponential(system: OdeSystem, request: ExecutionRequest) -> FloatArray:
    """Propagate an autonomous linear system with ``expm``; refuse any other system."""
    times = np.asarray(request.axis("t"))
    size = len(system.states)
    function = system.rhs(system.environment(request))

    def rate(t: float, y: FloatArray) -> FloatArray:
        return np.asarray(function(t, y), dtype=np.float64)

    origin = rate(float(times[0]), np.zeros(size))
    matrix = np.column_stack([rate(float(times[0]), row) - origin for row in np.eye(size)])
    probe = np.arange(1.0, size + 1.0) * 0.731
    for t in (float(times[0]), float(times[-1])):
        if not np.allclose(rate(t, probe), matrix @ probe, rtol=1e-12, atol=1e-12):
            raise ContractError("the matrix exponential oracle needs an autonomous linear system")
    propagator = np.asarray(expm(matrix * (times[1] - times[0])), dtype=np.float64)
    values = np.empty(request.shape)
    values[:, 0] = request.initial_state
    for index in range(1, times.size):
        values[:, index] = propagator @ values[:, index - 1]
    return values


def propagate_rk4(function: Rhs, t0: FloatArray, y0: FloatArray, step: float, n: int) -> FloatArray:
    """Advance many independent start points by ``step`` using ``n`` classical RK4 substeps."""
    h = step / n
    y = np.array(y0, dtype=np.float64)
    points = y.shape[1:]

    def rate(t: FloatArray, state: FloatArray) -> FloatArray:
        return np.stack([np.broadcast_to(part, points) for part in function(t, state)])

    with np.errstate(all="ignore"):
        for index in range(n):
            t = t0 + index * h
            k1 = rate(t, y)
            k2 = rate(t + h / 2, y + h / 2 * k1)
            k3 = rate(t + h / 2, y + h / 2 * k2)
            k4 = rate(t + h, y + h * k3)
            y = y + h / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
    return y


def solve_diffusion_crank_nicolson(
    problem: DiffusionProblem,
    request: ExecutionRequest,
    *,
    refine: int = 4,
    diffusivity_factor: float = 1.0,
    source: Node | None = None,
    initial: Node | None = None,
    left: Node | None = None,
    right: Node | None = None,
) -> FloatArray:
    """Solve on a mesh ``refine`` times finer in space, then restrict to the request's mesh."""
    spec = problem.problem
    x = np.asarray(request.axis("x"))
    t = np.asarray(request.axis("t"))
    env = problem.environment(request)
    fine = np.linspace(x[0], x[-1], (x.size - 1) * refine + 1)
    spacing = float(fine[1] - fine[0])
    step = float(t[1] - t[0])
    ratio = env[spec.diffusivity] * diffusivity_factor * step / (2 * spacing**2)
    source_at = compile_expression(problem.source if source is None else source)
    initial_at = compile_expression(problem.initial if initial is None else initial)
    left_at = compile_expression(problem.left if left is None else left)
    right_at = compile_expression(problem.right if right is None else right)
    interior = {**env, spec.space: fine[1:-1]}
    bands = np.zeros((3, fine.size - 2))
    bands[0, 1:] = -ratio
    bands[1] = 1 + 2 * ratio
    bands[2, :-1] = -ratio
    values = np.empty(request.shape)
    with np.errstate(all="ignore"):
        start = initial_at({**env, spec.space: fine})
        u = np.array(np.broadcast_to(start, fine.shape), dtype=np.float64)
        values[0] = u[::refine]
        source_before = source_at({**interior, spec.time: t[0]})
        for index in range(1, t.size):
            now = {spec.time: t[index]}
            source_after = source_at({**interior, **now})
            rhs = u[1:-1] + ratio * (u[2:] - 2 * u[1:-1] + u[:-2])
            rhs = rhs + step * 0.5 * (source_before + source_after)
            source_before = source_after
            u[0] = float(left_at({**env, **now}))
            u[-1] = float(right_at({**env, **now}))
            rhs[0] += ratio * u[0]
            rhs[-1] += ratio * u[-1]
            u[1:-1] = solve_banded((1, 1), bands, rhs, check_finite=False)
            values[index] = u[::refine]
    if not np.isfinite(values).all():
        raise SolverFailure("Crank-Nicolson produced non-finite values")
    return values
