"""Extensions are registered explicitly, described completely and recorded in plans."""

import numpy as np
import pytest
from support import contract_of, edit, errors, plan_of

from veriphys import plugins
from veriphys.errors import ContractError, PlanError, PlanIntegrityError
from veriphys.mutation import engine, operators
from veriphys.mutation.operators import ModelMutant, solution
from veriphys.oracles import registry as oracles
from veriphys.planning.planner import create_plan, verify_plan
from veriphys.planning.qualification import qualify
from veriphys.reporting.export import EXPORTERS
from veriphys.validators import registry as validators


@pytest.fixture(autouse=True)
def restore():
    """Registrations of a test must not reach other tests."""
    names, families = dict(oracles.BUILTINS), list(operators.OPERATORS)
    yield
    oracles.BUILTINS.clear()
    oracles.BUILTINS.update(names)
    operators.OPERATORS[:] = families


def exponential(_problem, request):
    times = np.asarray(request.axis("t"))
    rate = request.parameters[next(iter(request.parameters))]
    return request.initial_state[0] * np.exp(-rate * (times - times[0]))[None, :]


def provider(name="test.exponential"):
    return plugins.OracleProvider(
        name, "1.0.0", "ode", "Closed form.", exponential,
        {"equations": ("test",), "implementation": ("tests",), "libraries": ("numpy",),
         "datasets": (), "discretisation": (), "parameters": ("contract:parameter-values",),
         "conditions": ("contract:initial-and-boundary-data",),
         "tolerances": ("contract:tolerances",)},
        "analytical",
    )  # fmt: skip


def with_oracle(document, name="test.exponential"):
    claim = next(i for i in document["claims"] if i["predicate"]["kind"] == "reference_agreement")
    item = next(i for i in document["oracles"] if i["id"] == claim["predicate"]["oracle"])
    item["implementation"] = {"type": "builtin", "name": name}


def test_every_kind_is_described():
    rows = plugins.active_plugins()
    assert {row.kind for row in rows} == {
        "adapter", "exporter", "mutation", "oracle", "runner", "search", "validator",
    }  # fmt: skip
    assert len({(row.kind, row.id) for row in rows}) == len(rows)
    for row in rows:
        assert row.version and row.domains and row.summary and row.budget
        assert row.schema_versions == ("1.0",)
    assert all(row.dependencies for row in rows if row.kind == "oracle")
    assert [row.id for row in rows if not row.deterministic] == ["docker"]


def test_a_registered_oracle_is_used_and_recorded():
    base = contract_of("exponential-decay")
    packaged = plan_of("exponential-decay")
    contract = edit(base, lambda d: d.update(oracle_relationships=[]) or with_oracle(d))
    assert errors(contract)
    plugins.register_oracle(provider())
    assert not errors(contract)
    plan = create_plan(contract)
    assert "test.exponential" in {item.id for item in plan.oracles}
    assert all(row.status == "PASS" for row in qualify(contract, plan))
    # A plan from a different set of extensions is not silently accepted.
    with pytest.raises(PlanIntegrityError):
        verify_plan(packaged, base)


def test_names_cannot_be_taken_over():
    with pytest.raises(ContractError, match="already registered"):
        plugins.register_oracle(provider("ode.numerical.dop853"))
    with pytest.raises(PlanError, match="already registered"):
        plugins.register_operator(operators.OPERATORS[0])
    with pytest.raises(PlanError, match="already registered"):
        plugins.register_validator(validators.all_validators()[0])


def test_a_registered_operator_takes_part_and_stays_in_this_process(monkeypatch):
    class Frozen(plugins.MutationOperator):
        id = "test_frozen"
        domains = frozenset({"ode"})
        summary = "The state never changes."

        def generate(self, problem):
            exact = solution(problem)

            def constant(request):
                return np.repeat(exact(request)[:, :1], request.shape[1], axis=1)

            return [ModelMutant("test_frozen", self.id, self.summary, constant)]

    plugins.register_operator(Frozen())

    def refuse(*_args, **_kwargs):
        raise AssertionError("a worker process would not know the added operator")

    monkeypatch.setattr(engine, "ProcessPoolExecutor", refuse)
    summary = engine.run_model_mutants(
        contract_of("exponential-decay"), plan_of("exponential-decay"), jobs=4
    )
    record = next(item for item in summary.mutants if item.operator == "test_frozen")
    assert record.status == "KILLED" and "decay.reference" in record.killed_by


def test_exporters_cover_the_command_line_formats():
    assert set(EXPORTERS) == {"html", "json"}
