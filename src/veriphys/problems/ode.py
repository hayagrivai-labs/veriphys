"""First-order ODE systems declared by a contract."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

import numpy as np

from veriphys.contracts.expressions import Node, compile_expression, parse_expression
from veriphys.contracts.models import ODE_ADAPTER, Bounds, Contract, OdeProblem
from veriphys.contracts.units import conversion_factor
from veriphys.problems.points import CasePoint, DomainAxis
from veriphys.runners.protocol import ExecutionRequest, FloatArray

Rhs = Callable[[Any, Any], list[Any]]


class OdeSystem:
    """Numerical view of an ODE contract. It never sees candidate code."""

    domain = "ode"
    adapter = ODE_ADAPTER

    def __init__(self, contract: Contract) -> None:
        problem = contract.problem
        if not isinstance(problem, OdeProblem):
            raise TypeError("contract does not describe an ODE problem")
        self.contract = contract
        self.problem = problem
        self.states = tuple(item.symbol for item in problem.variables if item.role == "state")
        self.time = next(item.symbol for item in problem.variables if item.role == "independent")
        self.units = {item.symbol: item.unit for item in problem.variables}
        by_state = {item.state: item for item in problem.initial_conditions}
        self.initial_symbols = {state: by_state[state].symbol for state in self.states}
        self.parameter_symbols = {item.name: item.symbol for item in problem.parameters}
        names = {self.time, *self.states, *self.parameter_symbols.values()}
        self.derivatives: dict[str, Node] = {
            state: parse_expression(problem.derivatives[state], names) for state in self.states
        }
        parameter_axes = tuple(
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
        initial_axes = tuple(
            DomainAxis(
                "initial",
                state,
                by_state[state].range.min,
                by_state[state].range.max,
                by_state[state].nominal,
                Bounds(),
            )
            for state in self.states
        )
        self.axes: tuple[DomainAxis, ...] = parameter_axes + initial_axes
        units = contract.candidate.output_units
        self.output_scale: FloatArray = np.array(
            [[conversion_factor(units[state], self.units[state])] for state in self.states]
        )

    @property
    def components(self) -> tuple[str, ...]:
        return self.states

    def nominal(self) -> CasePoint:
        return CasePoint(
            {axis.name: axis.nominal for axis in self.axes if axis.group == "parameters"},
            {axis.name: axis.nominal for axis in self.axes if axis.group == "initial"},
        )

    def times(self, samples: int | None = None) -> tuple[float, ...]:
        """Uniform grid in plain Python arithmetic, identical on every platform."""
        grid = self.problem.grid
        count = grid.samples if samples is None else samples
        width = grid.stop - grid.start
        return tuple(grid.start + width * index / (count - 1) for index in range(count))

    def request(
        self,
        point: CasePoint,
        *,
        config: Mapping[str, bool | int | float | str] | None = None,
        replicate: int = 0,
        resolution: int | None = None,
    ) -> ExecutionRequest:
        times = self.times(resolution)
        return ExecutionRequest(
            adapter=self.adapter,
            parameters={item.name: point.parameters[item.name] for item in self.problem.parameters},
            initial_state=tuple(point.initial[state] for state in self.states),
            axes=(("t", times),),
            config={**self.contract.candidate.config, **(config or {})},
            shape=(len(self.states), len(times)),
            replicate=replicate,
        )

    def environment(self, request: ExecutionRequest) -> dict[str, Any]:
        """Map parameter and initial-value symbols to the numbers used by a request."""
        env: dict[str, Any] = {
            symbol: request.parameters[name] for name, symbol in self.parameter_symbols.items()
        }
        for state, value in zip(self.states, request.initial_state, strict=True):
            env[self.initial_symbols[state]] = value
        return env

    def output_environment(self, request: ExecutionRequest, values: FloatArray) -> dict[str, Any]:
        """Like :meth:`environment`, plus time and the state trajectories."""
        env = self.environment(request)
        env[self.time] = np.asarray(request.axis("t"))
        env.update({state: values[index] for index, state in enumerate(self.states)})
        return env

    def rhs(self, env: Mapping[str, Any], derivatives: Mapping[str, Node] | None = None) -> Rhs:
        """Return ``f(t, y)``; ``y`` may hold scalars or equally shaped arrays."""
        nodes = self.derivatives if derivatives is None else derivatives
        compiled = [compile_expression(nodes[state]) for state in self.states]
        scope = dict(env)
        time, states = self.time, self.states

        def function(t: Any, y: Any) -> list[Any]:
            scope[time] = t
            for index, state in enumerate(states):
                scope[state] = y[index]
            return [item(scope) for item in compiled]

        return function
