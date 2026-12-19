"""Break VeriPhys on purpose and check that its own curated suite notices.

The result describes this list of defects only. A suite can be incomplete, so a defect that is not
on the list may go unnoticed. Known blind spots are part of the list and are reported as such.
"""

from __future__ import annotations

import io
import tempfile
import zipfile
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import numpy as np

from veriphys.assurance.executor import PlanExecutor, read_supplemental
from veriphys.benchmarks.corpus import get_case
from veriphys.canonical import canonical_json, sha256_bytes
from veriphys.contracts.digest import canonical_contract
from veriphys.contracts.models import Contract
from veriphys.contracts.parser import load_json, parse_contract_data
from veriphys.contracts.semantics import NEEDS_TOLERANCE, require_valid
from veriphys.errors import VeriPhysError
from veriphys.evidence import capsule as cap
from veriphys.evidence.graph import evidence_graph
from veriphys.evidence.replay import replay_capsule
from veriphys.meta.controls import altered, bench, controls, memoised, reduced, surprises
from veriphys.mutation.engine import METHOD_SPECIFIC
from veriphys.mutation.operators import solution
from veriphys.oracles.closed_form import damping_regime
from veriphys.oracles.registry import OracleEvaluator, build_oracles
from veriphys.planning.models import FrozenPlan
from veriphys.planning.planner import create_plan, verify_plan
from veriphys.planning.qualification import require_qualified
from veriphys.problems import build_problem
from veriphys.reporting.build import meta_summary
from veriphys.reporting.models import (
    CandidateIdentity,
    MetaRecord,
    MetaSummary,
    Report,
    Status,
    combine,
)
from veriphys.runners.local import ModelRunner
from veriphys.runners.protocol import ExecutionRequest, FloatArray
from veriphys.validators.base import CheckContext, Validator
from veriphys.validators.decision import Measurement, decide
from veriphys.validators.registry import validator_for

Level = Literal["M1", "M2", "M3", "M4"]


class MetaSuiteError(VeriPhysError):
    """The unmodified verifier already disagrees with the curated expectations."""


# -- M1: validators and verdict rules ---------------------------------------------------------


class _Broken(Validator):
    """Wraps a validator and damages it in one way."""

    id = "broken"
    version = "0.0.0"
    summary = "deliberately damaged"

    def __init__(self, original: Validator, defect: str, case: str) -> None:
        self.original = original
        self.defect = defect
        self.case = case

    def requests(self, context: CheckContext, point: Any) -> list[ExecutionRequest]:
        return self.original.requests(context, point)

    def evaluate(self, context: CheckContext, requests: Any, outputs: Any) -> Measurement:
        if self.defect == "limits a billion times too large" and context.tolerance:
            tolerance = context.tolerance
            context = replace(
                context,
                tolerance=tolerance.model_copy(
                    update={
                        "absolute": tolerance.absolute * 1e9,
                        "relative": tolerance.relative * 1e9,
                    }
                ),
            )
        if self.defect == "only the first time level is examined":
            axis = 0 if context.problem.domain == "pde" else 1
            exact = bench(self.case).exact
            outputs = [
                np.where(np.indices(item.shape)[axis] == 0, item, exact(request))
                for request, item in zip(requests, outputs, strict=True)
            ]
        result = self.original.evaluate(context, requests, outputs)
        if self.defect == "always passes":
            return replace(result, status="PASS")
        if self.defect == "comparison is inverted":
            return replace(result, status={"PASS": "FAIL", "FAIL": "PASS"}.get(result.status, result.status))  # type: ignore[arg-type]  # fmt: skip  # noqa: E501
        if self.defect == "last component is ignored":
            rows = result.details["components"][:-1]
            bad = any(row["status"] == "FAIL" for row in rows)
            return replace(result, status="FAIL" if bad else "PASS")
        return result


_TWO_COMPONENTS = {
    "reference_agreement", "differential_agreement", "residual_bound", "initial_condition",
    "metamorphic_relation",
}  # fmt: skip
_ALONG_TIME = {
    "reference_agreement", "differential_agreement", "residual_bound", "invariant",
    "stability_or_domain",
}  # fmt: skip


def _validator_defects(kind: str, case: str) -> list[str]:
    defects = ["always passes", "comparison is inverted"]
    if kind in NEEDS_TOLERANCE:
        defects.append("limits a billion times too large")
    if case == "damped-oscillator" and kind in _TWO_COMPONENTS:
        defects.append("last component is ignored")
    if kind in _ALONG_TIME:
        defects.append("only the first time level is examined")
    return defects


def _validator_records() -> Iterable[MetaRecord]:
    for kind, case in dict.fromkeys((item.kind, item.case) for item in controls()):
        domain = bench(case).problem.domain
        original = validator_for(kind, domain)
        before = surprises(original, kind, case)
        if before:
            raise MetaSuiteError(f"validator {original.id} fails its own controls: {before[0]}")
        for defect in _validator_defects(kind, case):
            found = surprises(_Broken(original, defect, case), kind, case)
            name = defect.replace(" ", "_")
            yield _record(
                f"M1.{original.id}.{domain}.{name}", "M1",
                f"{original.id} ({domain}): {defect}",
                bool(found), found[0] if found else "all controls behave as before",
            )  # fmt: skip


_DECISIONS: tuple[tuple[float, float, str], ...] = (
    (0.5, 1.0, "PASS"), (1.0, 1.0, "PASS"), (1.5, 1.0, "FAIL"), (0.0, 0.0, "PASS"),
    (float("nan"), 1.0, "INCONCLUSIVE"), (float("inf"), 1.0, "INCONCLUSIVE"),
    (-1.0, 1.0, "INCONCLUSIVE"), (0.5, float("inf"), "INCONCLUSIVE"),
)  # fmt: skip
_COMBINATIONS: tuple[tuple[tuple[tuple[Status, bool], ...], Status], ...] = (
    ((("PASS", True), ("PASS", True)), "PASS"),
    ((("PASS", True), ("FAIL", True)), "FAIL"),
    ((("PASS", True), ("FAIL", False)), "FAIL"),
    ((("ERROR", True), ("FAIL", True)), "FAIL"),
    ((("PASS", True), ("ERROR", True)), "ERROR"),
    ((("INCONCLUSIVE", True), ("ERROR", True)), "ERROR"),
    ((("PASS", True), ("INCONCLUSIVE", True)), "INCONCLUSIVE"),
    ((("PASS", True), ("NOT_RUN", True)), "INCONCLUSIVE"),
    ((("PASS", True), ("INCONCLUSIVE", False)), "PASS"),
    ((("PASS", False),), "INCONCLUSIVE"),
    ((), "INCONCLUSIVE"),
)


def _any_pass(rows: Iterable[tuple[Status, bool]]) -> Status:
    return "PASS" if any(status == "PASS" for status, _ in rows) else "FAIL"


def _lenient(rows: Iterable[tuple[Status, bool]]) -> Status:
    result = combine(rows)
    return "PASS" if result == "INCONCLUSIVE" else result


def _error_is_fail(rows: Iterable[tuple[Status, bool]]) -> Status:
    result = combine(rows)
    return "FAIL" if result == "ERROR" else result


def _optional_fail_hidden(rows: Iterable[tuple[Status, bool]]) -> Status:
    return combine([row for row in rows if row[1]])


def _rule_records() -> Iterable[MetaRecord]:
    def wrong_decisions(function: Callable[[float, float], str]) -> list[str]:
        return [
            f"decide({error}, {limit}) should be {expected}"
            for error, limit, expected in _DECISIONS
            if function(error, limit) != expected
        ]

    def wrong_totals(function: Callable[[Iterable[tuple[Status, bool]]], Status]) -> list[str]:
        return [
            f"{list(rows)} should combine to {expected}"
            for rows, expected in _COMBINATIONS
            if function(list(rows)) != expected
        ]

    if wrong_decisions(decide) or wrong_totals(combine):
        raise MetaSuiteError("the verdict rules disagree with the curated table")
    decisions: dict[str, Callable[[float, float], str]] = {
        "inequality is reversed": lambda e, a: "PASS" if e >= a else "FAIL",
        "NaN counts as a pass": lambda e, a: "FAIL" if e > a else "PASS",
        "negative errors are accepted": lambda e, a: (
            "PASS" if np.isfinite(e) and np.isfinite(a) and e <= a else decide(e, a)
        ),
    }
    totals: dict[str, Callable[[Iterable[tuple[Status, bool]]], Status]] = {
        "one passing check is enough": _any_pass,
        "inconclusive counts as a pass": _lenient,
        "infrastructure errors count as failures": _error_is_fail,
        "failures of optional checks are hidden": _optional_fail_hidden,
    }
    results = [(name, wrong_decisions(item)) for name, item in decisions.items()]
    results += [(name, wrong_totals(item)) for name, item in totals.items()]
    for name, found in results:
        yield _record(
            f"M1.rules.{name.replace(' ', '_')}", "M1", f"verdict rules: {name}",
            bool(found), found[0] if found else "no curated row changed",
        )  # fmt: skip


# -- M2: oracles ------------------------------------------------------------------------------


class _WrongOracle(OracleEvaluator):
    """A reference solution with one mistake."""

    def __init__(self, original: OracleEvaluator, change: Callable[..., FloatArray]) -> None:
        super().__init__(original.problem, original.oracle)
        self.change = change

    def _compute(self, request: ExecutionRequest) -> FloatArray:
        return self.change(request, super()._compute)


def _parameters(request: ExecutionRequest, **changes: float) -> ExecutionRequest:
    return replace(request, parameters={**request.parameters, **changes})


def _wrong_branch(request: ExecutionRequest, exact: Callable[..., FloatArray]) -> FloatArray:
    p = request.parameters
    if damping_regime(p["mass"], p["damping"], p["stiffness"]) != "critical":
        return exact(request)
    t, g = np.asarray(request.axis("t")), p["damping"] / (2 * p["mass"])
    x = request.initial_state[0] * np.exp(-g * t)
    return np.array([x, -g * x])


def _edit(contract: Contract, change: Callable[[dict[str, Any]], None]) -> Contract:
    """Apply a change to the contract document and parse it again."""
    document = load_json(canonical_contract(contract).decode())
    change(document)
    return parse_contract_data(document)


def _rejected(action: Callable[[], object], cause: str) -> tuple[bool, str]:
    """Whether an action is refused for the expected reason. Any other refusal does not count."""
    try:
        action()
    except VeriPhysError as exc:
        codes = [item.code for item in getattr(exc, "diagnostics", ()) if item.severity == "error"]
        text = f"{type(exc).__name__}: {exc}" + (f" [{', '.join(codes)}]" if codes else "")
        return cause in text, text[:300]
    return False, "accepted without an error"


def _oracle_records() -> Iterable[MetaRecord]:
    item = bench("damped-oscillator")
    wrong: dict[str, Callable[..., FloatArray]] = {
        "stiffness is doubled": lambda r, exact: exact(
            _parameters(r, stiffness=2 * r.parameters["stiffness"])
        ),
        "damping is ignored": lambda r, exact: exact(_parameters(r, damping=0.0)),
        "wrong branch at critical damping": _wrong_branch,
        "initial velocity is ignored": lambda r, exact: exact(
            replace(r, initial_state=(r.initial_state[0], 0.0))
        ),
        "velocity has the wrong sign": lambda r, exact: exact(r) * np.array([[1.0], [-1.0]]),
    }
    for name, change in wrong.items():
        oracles = build_oracles(item.contract, item.problem)
        oracles["closed_form"] = _WrongOracle(oracles["closed_form"], change)
        runner = ModelRunner(item.exact, item.problem.output_scale)
        executor = PlanExecutor(item.contract, item.plan, runner, oracles=oracles)
        records = executor.run(search=False, minimise=False, skip_kinds=METHOD_SPECIFIC)
        failed = [r for r in records if r.status != "PASS"]
        yield _record(
            f"M2.closed_form.{name.replace(' ', '_')}", "M2", f"built-in oracle: {name}",
            bool(failed), failed[0].summary if failed else "contract qualification still passes",
        )  # fmt: skip

    def qualify(contract: Contract) -> object:
        return require_qualified(contract, create_plan(contract))

    decay, heat = reduced("exponential-decay"), reduced("heat-mms")
    damped = item.contract

    def set_expression(text: str) -> Callable[[dict[str, Any]], None]:
        def change(document: dict[str, Any]) -> None:
            document["oracles"][0]["implementation"]["expressions"]["y"] = text

        return change

    def wrong_source(document: dict[str, Any]) -> None:
        document["problem"]["source"] = "a*(pi/L)**2*U*exp(-t/T)*sin(pi*x/L)"

    def assert_independent(document: dict[str, Any]) -> None:
        document["oracle_relationships"][0]["asserted"] = "INDEPENDENT_EVIDENCE_ROUTE"

    def hide_provenance(document: dict[str, Any]) -> None:
        provenance = document["oracles"][0]["provenance"]
        for key in list(provenance):
            if key != "review":
                del provenance[key]
        document["oracle_relationships"][0]["asserted"] = "INDEPENDENT_EVIDENCE_ROUTE"

    def enormous_limit(document: dict[str, Any]) -> None:
        document["verification"]["tolerances"]["decay.reference"]["absolute"] = 1e300

    def call_solver_exact(document: dict[str, Any]) -> None:
        solver = next(item for item in document["oracles"] if item["kind"] == "numerical")
        solver["kind"] = "analytical"

    residual, false = "symbolic_residual is FAIL", "oracle.false_relationship"
    edits: dict[str, tuple[Contract, Callable[[dict[str, Any]], None], str]] = {
        "closed form grows instead of decaying": (decay, set_expression("y0*exp(k*t)"), residual),
        "closed form misses the initial value": (decay, set_expression("y0*exp(-k*t)/2"), residual),
        "closed form has the wrong dimension": (
            decay, set_expression("k*y0*exp(-k*t)"), "unit.inconsistent",
        ),
        "manufactured source lacks a term": (heat, wrong_source, residual),
        "limit larger than any error": (decay, enormous_limit, "noise.decay.reference"),
        "numerical solver declared as a closed form": (decay, call_solver_exact, "oracle.kind"),
        "shared dependency asserted as independent": (damped, assert_independent, false),
        "missing provenance asserted as independent": (decay, hide_provenance, false),
    }  # fmt: skip
    for name, (contract, edit, cause) in edits.items():

        def action(contract: Contract = contract, edit: Any = edit) -> object:
            return qualify(_edit(contract, edit))

        detected, evidence = _rejected(action, cause)
        yield _record(
            f"M2.contract.{name.replace(' ', '_')}", "M2", f"contract oracle: {name}",
            detected, evidence,
        )  # fmt: skip

    def forged_provenance(document: dict[str, Any]) -> None:
        """Two copies of one formula, described as if they had nothing in common."""
        copy = load_json(canonical_json(document["oracles"][0]).decode())
        copy["id"] = "second_form"
        for index, oracle in enumerate((document["oracles"][0], copy)):
            provenance = oracle["provenance"]
            for key in ("equations", "implementation", "libraries", "parameters", "conditions",
                        "tolerances"):  # fmt: skip
                provenance[key] = [f"invented:{index}:{key}"]
            provenance["review"] = {
                "status": "REVIEWED", "reviewers": ["invented"], "reference": "invented",
            }  # fmt: skip
        document["oracles"].append(copy)
        document["oracle_relationships"] = [
            {
                "between": ["closed_form", "second_form"],
                "asserted": "INDEPENDENT_EVIDENCE_ROUTE",
                "justification": "invented",
            }
        ]

    detected, evidence = _rejected(lambda: qualify(_edit(decay, forged_provenance)), "")
    yield _record(
        "M2.contract.invented_provenance", "M2",
        "contract oracle: false provenance that hides a common origin of two oracles",
        detected, evidence, expected="NOT_DETECTED",
    )  # fmt: skip


# -- M3: contracts and plans ------------------------------------------------------------------


def _rehash(plan: FrozenPlan, **changes: Any) -> FrozenPlan:
    """Change a plan and give it a fresh, self-consistent digest."""
    changed = plan.model_copy(update=changes)
    return changed.model_copy(update={"plan_digest": changed.content_digest()})


def _plan_records() -> Iterable[MetaRecord]:
    item = bench("damped-oscillator")
    contract, plan = item.contract, item.plan
    target = next(c for c in plan.checks if c.kind == "reference_agreement")
    if target.tolerance is None:
        raise MetaSuiteError("the reference check has no tolerance")
    loose = target.model_copy(
        update={"tolerance": target.tolerance.model_copy(update={"relative": 1e3})}
    )
    weakened = tuple(loose if c.id == target.id else c for c in plan.checks)
    fewer = tuple(c for c in plan.checks if c.id != target.id)
    single = target.model_copy(update={"points": target.points[:1]})
    optional = tuple(o.model_copy(update={"required": False}) for o in plan.obligations)

    def looser(document: dict[str, Any]) -> None:
        document["verification"]["tolerances"]["oscillator.reference"]["relative"] = 1e-3

    def set_version(document: dict[str, Any]) -> None:
        document["schema_version"] = "2.0"

    def wrong_unit(document: dict[str, Any]) -> None:
        document["problem"]["parameters"][0]["unit"] = "m"

    def unbounded(document: dict[str, Any]) -> None:
        document["problem"]["parameters"][1]["range"]["min"] = -1.0

    def supplemental(**changes: Any) -> bytes:
        check = {
            "id": "extra",
            "obligation_id": "oscillator.reference",
            "rationale": "seeded defect",
            "points": [{"parameters": {"mass": 1.0}}],
            **changes,
        }
        return canonical_json(
            {"schema": "veriphys.supplemental", "schema_version": "1.0", "checks": [check]}
        )

    def add(data: bytes) -> object:
        runner = ModelRunner(item.exact, item.problem.output_scale)
        return PlanExecutor(contract, plan, runner).run(
            search=False, supplemental=read_supplemental(data)
        )

    def optional_evidence(document: dict[str, Any]) -> None:
        claim = next(item for item in document["claims"] if item["required"])
        document["obligations"] = [
            {"id": "extra", "claim_id": claim["id"], "required": False},
            {"id": "main", "claim_id": claim["id"], "required": True},
        ]

    def constant_quantity(document: dict[str, Any]) -> None:
        claim = next(i for i in document["claims"] if i["predicate"]["kind"] == "invariant")
        claim["predicate"].update(quantity="m", unit="kg")

    def millimetres(document: dict[str, Any]) -> None:
        document["problem"]["variables"][1]["unit"] = "mm"

    actions: list[tuple[str, str, Callable[[], object]]] = [
        (
            "contract limit loosened after the freeze",
            "different contract",
            lambda: verify_plan(plan, _edit(contract, looser)),
        ),
        (
            "plan limit loosened",
            "recorded digest",
            lambda: verify_plan(plan.model_copy(update={"checks": weakened}), contract),
        ),
        (
            "plan limit loosened and digest recomputed",
            "compiles to",
            lambda: verify_plan(_rehash(plan, checks=weakened), contract),
        ),
        (
            "frozen check deleted and digest recomputed",
            "compiles to",
            lambda: verify_plan(_rehash(plan, checks=fewer), contract),
        ),
        (
            "sample points removed and digest recomputed",
            "compiles to",
            lambda: verify_plan(
                _rehash(
                    plan, checks=tuple(single if c.id == target.id else c for c in plan.checks)
                ),
                contract,
            ),
        ),
        (
            "obligations made optional and digest recomputed",
            "compiles to",
            lambda: verify_plan(_rehash(plan, obligations=optional), contract),
        ),
        (
            "another verifier build claimed",
            "different build",
            lambda: verify_plan(
                _rehash(
                    plan,
                    planner=plan.planner.model_copy(
                        update={"source_digest": sha256_bytes(b"other")}
                    ),
                ),
                contract,
            ),
        ),
        ("unknown schema version", "schema.version", lambda: _edit(contract, set_version)),
        (
            "inconsistent unit",
            "unit.inconsistent",
            lambda: require_valid(_edit(contract, wrong_unit)),
        ),
        (
            "range outside the declared constraint",
            "domain.constraint",
            lambda: require_valid(_edit(contract, unbounded)),
        ),
        (
            "supplemental check replaces a frozen check",
            "would replace a check",
            lambda: add(supplemental(id="oscillator.reference.fixed")),
        ),
        (
            "supplemental check changes a limit",
            "may only add points",
            lambda: add(supplemental(tolerance=1.0)),
        ),
        (
            "supplemental check deletes an obligation",
            "may only add points",
            lambda: add(supplemental(remove=True)),
        ),
        (
            "supplemental check for an unknown obligation",
            "no frozen obligation",
            lambda: add(supplemental(obligation_id="oscillator.unknown")),
        ),
        (
            "optional evidence attached to a required claim",
            "claim.weakened",
            lambda: require_valid(_edit(contract, optional_evidence)),
        ),
        (
            "invariant that names no state",
            "claim.vacuous",
            lambda: require_valid(_edit(contract, constant_quantity)),
        ),
        ("unit of another size", "unit.scale", lambda: require_valid(_edit(contract, millimetres))),
    ]
    for name, cause, action in actions:
        detected, evidence = _rejected(action, cause)
        yield _record(
            f"M3.{name.replace(' ', '_')}", "M3", f"contract or plan: {name}", detected, evidence
        )


# -- M4: evidence -----------------------------------------------------------------------------


def _archive(files: Iterable[tuple[str, bytes]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as archive:
        for name, data in files:
            archive.writestr(zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0)), data)
    return buffer.getvalue()


def _forge(
    files: Mapping[str, bytes],
    change: Callable[[dict[str, Any]], None],
    original: cap.Capsule | None = None,
) -> bytes:
    """Edit the report and recompute every checksum, manifest entry and graph that depends on it.

    With ``original``, everything that VeriPhys derives from check records is derived again too.
    """
    document = load_json(files[cap.REPORT].decode())
    change(document)
    # Parsed without the consistency check: the capsule reader has to find the forgery.
    report = Report.model_validate_json(canonical_json(document))
    if original is not None:
        report = cap.derived_report(original.contract, original.plan, report, original.runs)
    updated = {
        **files,
        cap.REPORT: report.to_json(),
        cap.EVIDENCE_GRAPH: canonical_json(evidence_graph(report)),
    }
    return cap.pack(updated, report)


def _hide_failure(document: dict[str, Any]) -> None:
    """Turn every failed check into a passed one."""
    for check in document["checks"]:
        if check["status"] == "FAIL":
            check.update(status="PASS", observed=0.0, counterexample=None, reason=None)
            check["sampling"].update(failed=0, passed=check["sampling"]["evaluated"])


def _change_headline(document: dict[str, Any]) -> None:
    document["overall_status"] = "PASS"


def _change_claim(document: dict[str, Any]) -> None:
    document["claims"][-1]["scope"] = "every input"


def _hide_run(document: dict[str, Any]) -> None:
    """Drop one run from the check that accounts for all of them."""
    check = document["checks"][0]
    check["request_digests"] = check["request_digests"][1:]


def _drop_failures(document: dict[str, Any]) -> None:
    """Delete failing obligations from the report."""
    bad = {row["id"] for row in document["obligations"] if row["status"] == "FAIL"}
    document["obligations"] = [r for r in document["obligations"] if r["id"] not in bad]
    document["checks"] = [r for r in document["checks"] if r["obligation_id"] not in bad]
    keep = {row["claim_id"] for row in document["obligations"]}
    document["claims"] = [row for row in document["claims"] if row["id"] in keep]
    document["overall_status"] = "PASS"


def _evidence_records() -> Iterable[MetaRecord]:
    # The engine imports this module, so the import has to wait until the suite runs.
    from veriphys.assurance.engine import assure

    contract = reduced("exponential-decay")
    plan = create_plan(contract)
    problem = build_problem(contract)
    exact = memoised(solution(problem))
    wrong = altered(exact, lambda _request, values: values * 1.01)
    identity = CandidateIdentity(label="seeded defect", digest=sha256_bytes(b"seeded defect"))
    with tempfile.TemporaryDirectory(prefix="veriphys-meta-") as folder:
        path = Path(folder) / "run.vpe"

        def record(function: Any) -> dict[str, bytes]:
            assure(
                contract, plan, ModelRunner(function, problem.output_scale), identity,
                evidence_path=path, mutation=False, meta=False,
            )  # fmt: skip
            return dict(cap.read_members(path))

        files = record(wrong)
        original = cap.read_capsule(path)
        if original.report.overall_status != "FAIL":
            raise MetaSuiteError("the seeded defect does not fail")
        if not replay_capsule(path).matches:
            raise MetaSuiteError("an untouched capsule does not replay")
        artifact = next(name for name in files if name.startswith("artifacts/"))
        flipped = bytearray(files[artifact])
        flipped[-40] ^= 1
        headline = files[cap.REPORT].replace(b'"overall_status":"FAIL"', b'"overall_status":"PASS"')
        members = list(files.items())
        loose = _edit(
            contract,
            lambda d: d["verification"]["tolerances"]["decay.reference"].update(relative=1.0),
        )

        def reread(data: bytes) -> Callable[[], object]:
            def action() -> object:
                path.write_bytes(data)
                return cap.read_capsule(path)

            return action

        def replayed(data: bytes) -> tuple[bool, str]:
            path.write_bytes(data)
            result = replay_capsule(path)
            return not result.matches, "; ".join(result.differences)[:300] or "replay agrees"

        tampering: list[tuple[str, str, Callable[[], object]]] = [
            (
                "stored output changed",
                "checksum mismatch",
                reread(_archive({**files, artifact: bytes(flipped)}.items())),
            ),
            (
                "verdict changed",
                "checksum mismatch",
                reread(_archive({**files, cap.REPORT: headline}.items())),
            ),
            (
                "verdict changed and checksums recomputed",
                "overall status does not follow",
                reread(_forge(files, _change_headline)),
            ),
            (
                "failing obligations removed and checksums recomputed",
                "frozen obligations",
                reread(_forge(files, _drop_failures)),
            ),
            (
                "contract replaced",
                "checksum mismatch",
                reread(_archive({**files, cap.CONTRACT: canonical_contract(loose)}.items())),
            ),
            (
                "member removed",
                "checksum list",
                reread(_archive(m for m in members if m[0] != artifact)),
            ),
            (
                "member added",
                "unexpected member",
                reread(_archive([*members, ("notes.txt", b"hello")])),
            ),
            (
                "member with a path outside the archive",
                "unexpected member",
                reread(_archive([*members, ("../outside.txt", b"hello")])),
            ),
            (
                "scope of a claim widened and checksums recomputed",
                "'claims' does not follow",
                reread(_forge(files, _change_claim)),
            ),
            (
                "run hidden and checksums recomputed",
                "no check accounts for",
                reread(_forge(files, _hide_run, original)),
            ),
        ]
        for name, cause, action in tampering:
            detected, evidence = _rejected(action, cause)
            yield _record(
                f"M4.{name.replace(' ', '_')}", "M4", f"capsule: {name}", detected, evidence
            )
        detected, evidence = replayed(_forge(files, _hide_failure, original))
        yield _record(
            "M4.every_verdict_rewritten_consistently", "M4",
            "capsule: every verdict and checksum rewritten, stored outputs unchanged",
            detected, evidence,
        )  # fmt: skip
        record(exact)
        detected, evidence = replayed(path.read_bytes())
        yield _record(
            "M4.outputs_of_another_program", "M4",
            "capsule: complete, self-consistent forgery with the outputs of another program",
            detected, evidence, expected="NOT_DETECTED",
        )  # fmt: skip


# -- suite ------------------------------------------------------------------------------------


def _record(
    identifier: str,
    level: Level,
    defect: str,
    detected: bool,
    evidence: str,
    expected: Literal["DETECTED", "NOT_DETECTED"] = "DETECTED",
) -> MetaRecord:
    return MetaRecord(
        id=identifier, level=level, defect=defect, expected=expected, detected=detected,
        evidence=evidence,
    )  # fmt: skip


@lru_cache(maxsize=1)
def run_meta_suite() -> MetaSummary:
    """Run the curated suite once per process. It uses packaged cases, not the user's contract."""
    get_case("damped-oscillator")
    records = (
        *_validator_records(),
        *_rule_records(),
        *_oracle_records(),
        *_plan_records(),
        *_evidence_records(),
    )
    return meta_summary(records)
