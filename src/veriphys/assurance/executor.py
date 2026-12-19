"""Executes the checks of a frozen plan against one runner.

The same executor serves candidates, mutants, contract qualification and replay. It can add
evidence to a plan but has no operation that removes or relaxes a check.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Annotated, Any, Literal, cast

import numpy as np
from pydantic import Field, JsonValue, ValidationError

from veriphys.assurance.evaluation import PointResult, evaluate_points
from veriphys.canonical import canonical_json
from veriphys.contracts.digest import contract_digest
from veriphys.contracts.models import Contract, Identifier, StrictModel, Symbol, Text
from veriphys.contracts.parser import parse_document
from veriphys.errors import ContractError, PlanIntegrityError, RunnerError
from veriphys.obligations.compiler import (
    INTERFACE_CLAIM,
    REPEATABILITY_OBLIGATION,
    implicit_claim,
)
from veriphys.oracles.registry import OracleEvaluator, build_oracles
from veriphys.planning.models import FrozenPlan, PlannedCheck
from veriphys.problems import CasePoint, build_problem, require_inside
from veriphys.reporting.models import (
    CheckRecord,
    Counterexample,
    SamplingRecord,
    Status,
)
from veriphys.runners.base import ExecutionSession, RunnerBackend
from veriphys.runners.protocol import ExecutionRequest
from veriphys.search.engine import AdaptiveSearch, SearchStrategy
from veriphys.validators.base import CheckContext, Validator
from veriphys.validators.decision import Measurement, norm
from veriphys.validators.registry import validator_for

SecondRun = Literal["REPRODUCED", "NOT_REPRODUCED", "NOT_EXECUTED"]
VIOLATING = frozenset({"INVALID_OUTPUT", "CANDIDATE_EXCEPTION"})
BUDGETS = frozenset({"TIMEOUT", "RESOURCE_LIMIT"})


class SupplementalPoint(StrictModel):
    """Inputs to test in addition to the plan. Omitted inputs are nominal."""

    parameters: dict[Symbol, float] = Field(default_factory=dict)
    initial: dict[Symbol, float] = Field(default_factory=dict)


class SupplementalCheck(StrictModel):
    """Extra evidence for an existing obligation. It can only add failures, never remove them."""

    id: Identifier
    obligation_id: str
    rationale: Text
    points: Annotated[tuple[SupplementalPoint, ...], Field(min_length=1, max_length=64)]


class SupplementalDocument(StrictModel):
    schema_: Literal["veriphys.supplemental"] = Field(alias="schema")
    schema_version: Literal["1.0"]
    checks: Annotated[tuple[SupplementalCheck, ...], Field(min_length=1, max_length=64)]


def read_supplemental(data: bytes) -> tuple[SupplementalCheck, ...]:
    """Parse supplemental checks. Fields that could weaken a plan do not exist in the schema."""
    try:
        document = parse_document(data, is_json=True)
        return SupplementalDocument.model_validate_json(canonical_json(document)).checks
    except ContractError as exc:
        raise PlanIntegrityError(f"supplemental checks are not readable: {exc}") from exc
    except ValidationError as exc:
        first = exc.errors(include_url=False, include_input=False)[0]
        where = ".".join(str(part) for part in first["loc"])
        raise PlanIntegrityError(
            f"supplemental checks may only add points to frozen obligations ({where}: "
            f"{first['msg']})"
        ) from exc


def _common_unit(measurement: Measurement | None) -> str | None:
    """The unit of the measured error, when all components share one."""
    if measurement is None:
        return None
    units = {row["unit"] for row in measurement.details.get("components", []) if "unit" in row}
    return str(units.pop()) if len(units) == 1 else None


class PlanExecutor:
    """Runs a plan and builds check, obligation and claim records."""

    def __init__(
        self,
        contract: Contract,
        plan: FrozenPlan,
        runner: RunnerBackend,
        candidate_digest: str = "sha256:none",
        oracles: Mapping[str, OracleEvaluator] | None = None,
        strategy: SearchStrategy | None = None,
    ) -> None:
        self.strategy = strategy or AdaptiveSearch()
        self.contract = contract
        self.plan = plan
        self.candidate_digest = candidate_digest
        self.problem = build_problem(contract)
        self.claims = {claim.id: claim for claim in contract.claims}
        self.claims[INTERFACE_CLAIM] = implicit_claim()
        # Evaluators only cache reference values, so runs of one contract may share them.
        self.oracles = oracles if oracles is not None else build_oracles(contract, self.problem)
        self.session = ExecutionSession(
            runner, max_cases=plan.budgets.max_cases, max_seconds=plan.budgets.max_seconds
        )
        self.runner_error: str | None = None
        self.unrepeatable: list[tuple[CasePoint, float, str]] = []

    # -- entry points -----------------------------------------------------------------------

    def run(
        self,
        *,
        search: bool = True,
        minimise: bool = True,
        skip_kinds: frozenset[str] = frozenset(),
        supplemental: Sequence[SupplementalCheck] = (),
    ) -> list[CheckRecord]:
        """Execute fixed checks in one batch, then searches, then supplemental checks."""
        self._validate_supplemental(supplemental)
        planned = [item for item in self.plan.checks if item.kind not in skip_kinds]
        fixed = [item for item in planned if item.mode == "fixed" and item.points]
        self._prefetch(fixed)
        records: list[CheckRecord] = []
        results: dict[str, list[PointResult]] = {}
        for item in fixed:
            record, points = self._guard(item, lambda item=item: self._fixed(item, minimise))
            records.append(record)
            results[item.obligation_id] = points
        for item in planned:
            if item.mode != "search":
                continue
            known = results.get(item.obligation_id, [])
            if not search:
                records.append(self._record(item, "NOT_RUN", "search was not requested"))
            elif any(point.status == "FAIL" for point in known):
                records.append(
                    self._record(item, "NOT_RUN", "a fixed point already violates this obligation")
                )
            else:
                records.append(
                    self._guard(
                        item,
                        lambda item=item, known=known: (self._search(item, known, minimise), []),
                    )[0]
                )
        for extra in supplemental:
            records.append(self._supplemental(extra, minimise))
        records = [self._repeatability(item) for item in records]
        conformance = [item for item in planned if item.kind == "output_conformance"]
        records = [self._conformance(item) for item in conformance] + records
        order = {item.id: index for index, item in enumerate(self.plan.checks)}
        batches = self.session.batch_of
        return [
            record.model_copy(
                update={
                    "execution_ids": tuple(
                        sorted({batches[d] for d in record.request_digests if d in batches})
                    )
                }
            )
            for record in sorted(records, key=lambda r: order.get(r.check_id, len(order)))
        ]

    # -- helpers ----------------------------------------------------------------------------

    def context(self, check: PlannedCheck) -> tuple[Validator, CheckContext]:
        validator = validator_for(check.kind, self.problem.domain)
        if (validator.id, validator.version) != (check.validator_id, check.validator_version):
            raise PlanIntegrityError(f"validator of check {check.id!r} is not the planned one")
        oracle = self.oracles[check.oracle_ids[0]] if check.oracle_ids else None
        claim = self.claims[check.claim_id]
        return validator, CheckContext(self.problem, claim, check.tolerance, oracle)

    def _guard(self, check: PlannedCheck, action: Any) -> tuple[CheckRecord, list[PointResult]]:
        """Turn an infrastructure failure into ERROR records, never into FAIL or PASS."""
        if self.runner_error is None:
            try:
                return cast(tuple[CheckRecord, list[PointResult]], action())
            except RunnerError as exc:
                self.runner_error = f"{type(exc).__name__}: {exc}"
            except ContractError as exc:  # for example an oracle that fails at a searched point
                return self._record(check, "ERROR", f"the contract cannot be evaluated: {exc}"), []
        return self._record(check, "ERROR", self.runner_error), []

    def _prefetch(self, checks: Sequence[PlannedCheck]) -> None:
        requests: list[ExecutionRequest] = []
        try:
            for item in checks:
                validator, context = self.context(item)
                for point in item.points:
                    requests += validator.requests(context, point.to_point())
            self.session.run(requests)
        except ContractError:
            return  # the check itself will meet the same problem and record it
        except RunnerError as exc:
            self.runner_error = f"{type(exc).__name__}: {exc}"

    def _validate_supplemental(self, extras: Sequence[SupplementalCheck]) -> None:
        frozen = {item.id for item in self.plan.checks}
        kinds = {item.id: item.kind for item in self.plan.obligations}
        seen: set[str] = set()
        for extra in extras:
            name = f"supplemental.{extra.id}"
            if extra.id in frozen or name in frozen or name in seen:
                raise PlanIntegrityError(f"supplemental check {extra.id!r} would replace a check")
            seen.add(name)
            kind = kinds.get(extra.obligation_id)
            if kind is None:
                raise PlanIntegrityError(
                    f"supplemental check {extra.id!r} refers to no frozen obligation"
                )
            if (
                kind == "output_conformance"
                or not validator_for(kind, self.problem.domain).searchable
            ):
                raise PlanIntegrityError(
                    f"obligation {extra.obligation_id!r} takes no extra points"
                )
            for point in extra.points:
                require_inside(self._complete(point), self.problem.axes)

    def _complete(self, point: SupplementalPoint) -> CasePoint:
        nominal = self.problem.nominal()
        return CasePoint(
            {**nominal.parameters, **point.parameters}, {**nominal.initial, **point.initial}
        )

    # -- checks -----------------------------------------------------------------------------

    def _fixed(self, check: PlannedCheck, minimise: bool) -> tuple[CheckRecord, list[PointResult]]:
        validator, context = self.context(check)
        points = [item.to_point() for item in check.points]
        results = evaluate_points(validator, context, points, self.session)
        return self._summarise(check, validator, context, results, minimise), results

    def _supplemental(self, extra: SupplementalCheck, minimise: bool) -> CheckRecord:
        base = next(
            item
            for item in self.plan.checks
            if item.obligation_id == extra.obligation_id and item.mode == "fixed"
        )
        check = base.model_copy(
            update={"id": f"supplemental.{extra.id}", "strategy": f"supplied: {extra.rationale}"}
        )

        def action() -> tuple[CheckRecord, list[PointResult]]:
            validator, context = self.context(check)
            points = [self._complete(item) for item in extra.points]
            usable = [item for item in points if validator.applicable(context, item)]
            if not usable:
                reason = "the claim does not apply at the supplied points"
                return self._record(check, "NOT_RUN", reason), []
            results = evaluate_points(validator, context, usable, self.session)
            return self._summarise(check, validator, context, results, minimise), results

        record = self._guard(check, action)[0]
        return record.model_copy(update={"mode": "supplemental", "required": False})

    def _search(self, check: PlannedCheck, known: list[PointResult], minimise: bool) -> CheckRecord:
        validator, context = self.context(check)
        policy = self.plan.search
        found = self.strategy.explore(validator, context, self.session, known, policy, check.seed)
        sampling = SamplingRecord(
            strategy=check.strategy,
            seed=check.seed,
            planned=policy.rounds * policy.cases_per_round,
            evaluated=found.cases,
            passed=found.cases - found.inconclusive - int(found.original is not None),
            failed=int(found.original is not None),
            inconclusive=found.inconclusive,
            uninformative=0,
            excluded=0,
        )
        details: dict[str, JsonValue] = {"rounds": cast(JsonValue, found.history)}
        digests = tuple(sorted(found.request_digests))
        if found.original is not None:
            record = self._summarise(check, validator, context, [found.original], minimise)
            return record.model_copy(
                update={
                    "sampling": sampling,
                    "details": {**record.details, **details},
                    "request_digests": digests,
                }
            )
        if found.cases == 0 or found.inconclusive:
            if found.cases:
                reason = f"{found.inconclusive} of {found.cases} cases gave no valid evidence"
            elif self.session.remaining_cases() <= 0:
                reason = "no case could be executed within the budget"
            else:
                reason = "no further applicable point was found in the domain"
            record = self._record(check, "INCONCLUSIVE", reason)
        else:
            record = self._record(
                check,
                "PASS",
                None,
                f"no violation found in {found.cases} further cases; this is not a proof",
            )
        best = found.best.measurement if found.best else None
        return record.model_copy(
            update={
                "sampling": sampling,
                "details": details,
                "observed": best.observed if best else None,
                "allowed": best.allowed if best else None,
                "unit": _common_unit(best),
                "request_digests": digests,
                "worst_point": found.best.point.to_dict() if found.best else None,
            }
        )

    def _repeatability(self, record: CheckRecord) -> CheckRecord:
        """Count runs that were repeated to confirm a violation and gave something else."""
        if record.obligation_id != REPEATABILITY_OBLIGATION or not self.unrepeatable:
            return record
        point, largest, text = self.unrepeatable[0]
        failed = len(self.unrepeatable)
        return record.model_copy(
            update={
                "status": "FAIL",
                "reason": None,
                "summary": f"{text}, found when a violation was confirmed by a second run",
                "observed": largest,
                "allowed": 0.0,
                "worst_point": point.to_dict(),
                "sampling": record.sampling.model_copy(
                    update={
                        "planned": record.sampling.planned + failed,
                        "evaluated": record.sampling.evaluated + failed,
                        "failed": record.sampling.failed + failed,
                    }
                ),
            }
        )

    def _conformance(self, check: PlannedCheck) -> CheckRecord:
        records = list(self.session.records.values())
        violations = [item for item in records if item[1].status in VIOLATING]
        missing = [item for item in records if not item[1].ok and item[1].status not in VIOLATING]
        counts = Counter(outcome.status for _, outcome in records)
        status: Status
        reason = None
        if self.runner_error is not None and not violations:
            status, reason = "ERROR", self.runner_error
        elif violations:
            status = "FAIL"
        elif missing or not records:
            status = "INCONCLUSIVE"
            first = missing[0][1] if missing else None
            reason = f"{first.status}: {first.message}" if first else "no request was executed"
        else:
            status = "PASS"
        summary = f"{counts.get('OK', 0)} of {len(records)} executed requests gave valid output"
        worst = None
        if violations:
            request, outcome = violations[0]
            summary += f"; first violation is {outcome.status}: {outcome.message}"
            worst = {
                "parameters": dict(request.parameters),
                "initial": dict(zip(self.problem.components, request.initial_state, strict=False)),
            }
        base = self._record(check, status, reason, summary)
        digests = tuple(sorted(request.digest for request, _ in records))
        return base.model_copy(
            update={
                "sampling": SamplingRecord(
                    strategy=check.strategy,
                    seed=check.seed,
                    planned=len(records),
                    evaluated=len(records),
                    passed=counts.get("OK", 0),
                    failed=len(violations),
                    inconclusive=len(missing),
                    uninformative=0,
                    excluded=0,
                ),
                "worst_point": worst,
                "details": {"outcomes": dict(sorted(counts.items()))},
                "request_digests": digests,
                "predicate": implicit_claim().statement,
            }
        )

    # -- records ----------------------------------------------------------------------------

    def _summarise(
        self,
        check: PlannedCheck,
        validator: Validator,
        context: CheckContext,
        results: list[PointResult],
        minimise: bool,
    ) -> CheckRecord:
        counts = Counter(item.status for item in results)
        informative = [r for r in results if r.measurement and r.measurement.informative]
        status: Status
        reason = None
        if counts["FAIL"]:
            status = "FAIL"
        elif counts["INCONCLUSIVE"]:
            status = "INCONCLUSIVE"
            first = next(item for item in results if item.status == "INCONCLUSIVE")
            reason = f"{counts['INCONCLUSIVE']} of {len(results)} points: {first.reason}"
        elif not informative:
            status = "INCONCLUSIVE"
            reason = "no sampled point could have exposed a defect"
        else:
            status = "PASS"
        failures = [item for item in results if item.status == "FAIL"]
        worst = max(failures or informative or results, key=lambda item: item.ratio)
        measurement = worst.measurement
        counterexample = None
        if failures and measurement is not None:
            counterexample = self._counterexample(check, validator, context, worst, minimise)
            if counterexample is not None and counterexample.second_run == "NOT_REPRODUCED":
                status = "INCONCLUSIVE"
                reason = "a violation was observed, but a second run did not reproduce it"
        details = dict(measurement.details) if measurement else {}
        record = self._record(check, status, reason, worst.reason)
        return record.model_copy(
            update={
                "sampling": SamplingRecord(
                    strategy=check.strategy,
                    seed=check.seed,
                    planned=len(results),
                    evaluated=len(results),
                    passed=counts["PASS"],
                    failed=counts["FAIL"] if status == "FAIL" else 0,
                    inconclusive=counts["INCONCLUSIVE"],
                    uninformative=len(results) - len(informative) - counts["INCONCLUSIVE"],
                    excluded=check.excluded_points,
                ),
                "observed": measurement.observed if measurement else None,
                "allowed": measurement.allowed if measurement else None,
                "unit": _common_unit(measurement),
                "worst_point": worst.point.to_dict(),
                "details": details,
                "request_digests": tuple(
                    sorted({digest for item in results for digest in item.request_digests})
                ),
                "counterexample": counterexample,
            }
        )

    def _counterexample(
        self,
        check: PlannedCheck,
        validator: Validator,
        context: CheckContext,
        failing: PointResult,
        minimise: bool,
    ) -> Counterexample | None:
        best, history = failing, cast(list[dict[str, Any]], [])
        second: SecondRun = "NOT_EXECUTED"
        if minimise and validator.searchable:
            iterations = self.plan.search.shrink_iterations
            best, history = self.strategy.shrink(
                validator, context, self.session, failing, iterations
            )
        if minimise:
            second = self._second_run(validator, context, best)
        measurement = best.measurement
        if measurement is None or measurement.observed is None or measurement.allowed is None:
            return None
        point = best.point.to_dict()
        supplemental = {
            "schema": "veriphys.supplemental",
            "schema_version": "1.0",
            "checks": [
                {
                    "id": "counterexample",
                    "obligation_id": check.obligation_id,
                    "rationale": "replays a recorded counterexample",
                    "points": [point],
                }
            ],
        }
        return Counterexample(
            claim_id=check.claim_id,
            obligation_id=check.obligation_id,
            point=point,
            original_point=failing.point.to_dict(),
            summary=measurement.summary,
            observed=measurement.observed,
            allowed=measurement.allowed,
            ratio=measurement.ratio,
            original_ratio=failing.measurement.ratio if failing.measurement else None,
            oracle_ids=check.oracle_ids,
            minimality="heuristic",
            minimisation_history=tuple(history),
            second_run=second,
            seed=check.seed,
            request_digests=best.request_digests,
            contract_digest=contract_digest(self.contract),
            candidate_digest=self.candidate_digest,
            reproduction={
                "supplemental_document": cast(JsonValue, supplemental),
                "command": (
                    "veriphys run CONTRACT --candidate CANDIDATE --supplemental counterexample.json"
                ),
            },
        )

    def _second_run(
        self, validator: Validator, context: CheckContext, result: PointResult
    ) -> SecondRun:
        """Run the same inputs again, in a new batch, and judge them again."""
        plan = validator.requests(context, result.point)
        if not plan:
            return "REPRODUCED"  # the check does not depend on the candidate
        again = [replace(request, replicate=request.replicate + 100) for request in plan]
        outcomes = self.session.run(again)
        if any(item.status == "NOT_EXECUTED" for item in outcomes):
            return "NOT_EXECUTED"
        for first, repeated in zip(self.session.run(plan), outcomes, strict=True):
            if first.values is None or (repeated.values is None and repeated.status in BUDGETS):
                continue
            if repeated.values is None:
                text = f"a repeated request gave {repeated.status}"
                self.unrepeatable.append((result.point, 1.0, text))
            elif not np.array_equal(first.values, repeated.values):
                largest = norm((first.values - repeated.values) * self.problem.output_scale, "max")
                text = f"a repeated request differs by up to {largest:.3g}"
                self.unrepeatable.append((result.point, largest, text))
        if not all(item.ok for item in outcomes):
            return "NOT_REPRODUCED"
        arrays = [
            item.values * self.problem.output_scale for item in outcomes if item.values is not None
        ]
        status = validator.evaluate(context, plan, arrays).status
        return "REPRODUCED" if status == "FAIL" else "NOT_REPRODUCED"

    def _record(
        self, check: PlannedCheck, status: Status, reason: str | None, summary: str | None = None
    ) -> CheckRecord:
        """A record without measurements; callers fill in what they know."""
        assumptions: tuple[str, ...] = ()
        predicate = ""
        if check.kind != "output_conformance":
            validator = validator_for(check.kind, self.problem.domain)
            assumptions, predicate = validator.assumptions, validator.summary
        return CheckRecord(
            check_id=check.id,
            obligation_id=check.obligation_id,
            claim_id=check.claim_id,
            status=status,
            required=check.required,
            mode=check.mode,
            predicate=predicate,
            summary=summary or reason or "",
            reason=reason,
            validator_id=check.validator_id,
            validator_version=check.validator_version,
            oracle_ids=check.oracle_ids,
            tolerance=check.tolerance,
            sampling=SamplingRecord(
                strategy=check.strategy,
                seed=check.seed,
                planned=len(check.points),
                evaluated=0,
                passed=0,
                failed=0,
                inconclusive=0,
                uninformative=0,
                excluded=check.excluded_points,
            ),
            observed=None,
            allowed=None,
            unit=None,
            worst_point=None,
            details={},
            assumptions=assumptions,
            request_digests=(),
            execution_ids=(),
            counterexample=None,
        )
