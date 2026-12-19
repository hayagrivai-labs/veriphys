"""One-dimensional diffusion with Dirichlet data, declared by a contract."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

import numpy as np

from veriphys.contracts.expressions import Node, compile_expression, parse_expression
from veriphys.contracts.models import PDE_ADAPTER, Contract, PdeGrid, PdeProblem
from veriphys.contracts.units import conversion_factor
from veriphys.errors import ContractError
from veriphys.problems.points import CasePoint, DomainAxis
from veriphys.runners.protocol import ExecutionRequest, FloatArray

MAX_TIME_STEPS = 20_000


def time_steps(grid: PdeGrid, nodes: int, length: float, diffusivity: float) -> int:
    """Number of time steps that keeps the declared diffusion number on a mesh of ``nodes``."""
    spacing = length / (nodes - 1)
    largest_step = grid.diffusion_number * spacing * spacing / diffusivity
    return max(4, math.ceil(grid.stop / largest_step - 1e-9))


class DiffusionProblem:
    """Numerical view of a ``diffusion_1d`` contract. It never sees candidate code."""

    domain = "pde"
    adapter = PDE_ADAPTER

    def __init__(self, contract: Contract) -> None:
        problem = contract.problem
        if not isinstance(problem, PdeProblem):
            raise TypeError("contract does not describe a PDE problem")
        self.contract = contract
        self.problem = problem
        self.units = {item.symbol: item.unit for item in problem.variables}
        self.parameter_symbols = {item.name: item.symbol for item in problem.parameters}
        self.symbol_names = {symbol: name for name, symbol in self.parameter_symbols.items()}
        parameters = set(self.parameter_symbols.values())
        self.source: Node = parse_expression(
            problem.source, {problem.space, problem.time, *parameters}
        )
        self.initial: Node = parse_expression(problem.initial, {problem.space, *parameters})
        self.left: Node = parse_expression(problem.boundary_left, {problem.time, *parameters})
        self.right: Node = parse_expression(problem.boundary_right, {problem.time, *parameters})
        self.axes: tuple[DomainAxis, ...] = tuple(
            DomainAxis(
                "parameters",
                item.name,
                item.range.min,
                item.range.max,
                item.nominal,
                item.constraint,
            )
            for item in problem.parameters
        )
        output_unit = contract.candidate.output_units[problem.field]
        self.output_scale: FloatArray = np.array(
            [[conversion_factor(output_unit, self.units[problem.field])]]
        )

    @property
    def components(self) -> tuple[str, ...]:
        return (self.problem.field,)

    def nominal(self) -> CasePoint:
        return CasePoint({axis.name: axis.nominal for axis in self.axes}, {})

    def mesh(
        self, point: CasePoint, nodes: int | None = None
    ) -> tuple[tuple[float, ...], tuple[float, ...]]:
        """Uniform mesh whose time step keeps the declared diffusion number or less."""
        grid = self.problem.grid
        count = grid.nodes if nodes is None else nodes
        length = point.parameters[self.symbol_names[self.problem.length]]
        diffusivity = point.parameters[self.symbol_names[self.problem.diffusivity]]
        steps = time_steps(grid, count, length, diffusivity)
        if steps > MAX_TIME_STEPS:
            raise ContractError(
                f"the declared grid needs {steps} time steps at {dict(point.parameters)}; "
                f"the limit is {MAX_TIME_STEPS}"
            )
        x = tuple(length * index / (count - 1) for index in range(count))
        t = tuple(grid.stop * index / steps for index in range(steps + 1))
        return x, t

    def request(
        self,
        point: CasePoint,
        *,
        config: Mapping[str, bool | int | float | str] | None = None,
        replicate: int = 0,
        resolution: int | None = None,
    ) -> ExecutionRequest:
        x, t = self.mesh(point, resolution)
        return ExecutionRequest(
            adapter=self.adapter,
            parameters={item.name: point.parameters[item.name] for item in self.problem.parameters},
            initial_state=(),
            axes=(("t", t), ("x", x)),
            config={**self.contract.candidate.config, **(config or {})},
            shape=(len(t), len(x)),
            replicate=replicate,
        )

    def environment(self, request: ExecutionRequest) -> dict[str, Any]:
        """Map parameter symbols to the numbers used by a request."""
        return {symbol: request.parameters[name] for name, symbol in self.parameter_symbols.items()}

    def evaluate_field(self, node: Node, request: ExecutionRequest) -> FloatArray:
        """Evaluate an expression of space and time on the whole mesh, shape ``(nt, nx)``."""
        env = self.environment(request)
        env[self.problem.time] = np.asarray(request.axis("t"))[:, None]
        env[self.problem.space] = np.asarray(request.axis("x"))[None, :]
        with np.errstate(all="ignore"):
            values = compile_expression(node)(env)
        return np.array(np.broadcast_to(values, request.shape), dtype=np.float64)
