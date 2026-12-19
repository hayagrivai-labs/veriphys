"""Implementation of each command. Every function returns the process exit code."""

from __future__ import annotations

import json
import platform
import sys
from argparse import Namespace
from importlib import metadata
from pathlib import Path
from typing import Any, cast

from veriphys._version import __version__
from veriphys.assurance.engine import EXIT_CODES, AssuranceResult, assure, run_assurance
from veriphys.benchmarks.corpus import load_corpus
from veriphys.benchmarks.runner import ProgramResult, run_suite
from veriphys.canonical import canonical_json
from veriphys.cli.output import say
from veriphys.contracts.digest import contract_digest
from veriphys.contracts.models import Contract
from veriphys.contracts.parser import read_contract
from veriphys.contracts.semantics import validate_contract
from veriphys.errors import (
    CapsuleError,
    ReportError,
    RunnerError,
    RunnerUnavailableError,
    VeriPhysError,
)
from veriphys.evidence.capsule import NOT_CHECKED, describe, read_capsule
from veriphys.evidence.replay import replay
from veriphys.integrations.predictions import export_requests, load_predictions
from veriphys.meta.suite import run_meta_suite
from veriphys.planning.models import FrozenPlan
from veriphys.planning.planner import create_plan, verifier_digest
from veriphys.planning.qualification import require_qualified
from veriphys.reporting.build import NOISE_PREFIX
from veriphys.reporting.export import EXPORTERS
from veriphys.reporting.models import Report, report_from_json
from veriphys.runners.candidate import load_candidate
from veriphys.runners.docker import (
    DockerRunner,
    build_image,
    daemon_information,
    default_image_tag,
    resolve_image,
)
from veriphys.schemas import load_schema
from veriphys.sdk import load_contract, load_plan

MAX_INPUT_BYTES = 600_000_000


def _write(path: str, data: bytes) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)


def _read(path: str) -> bytes:
    source = Path(path)
    if source.stat().st_size > MAX_INPUT_BYTES:
        raise VeriPhysError(f"{source.name} is too large")
    return source.read_bytes()


def _print_json(document: Any) -> None:
    say(json.dumps(document, indent=2, ensure_ascii=True))


def _plan(arguments: Namespace, contract: Contract) -> FrozenPlan:
    return load_plan(arguments.plan) if arguments.plan else create_plan(contract)


# -- contracts and plans ------------------------------------------------------------------------


def init(arguments: Namespace) -> int:
    cases = {case.name: case for suite in load_corpus().values() for case in suite.cases}
    case = cases.get(arguments.template)
    if case is None:
        raise VeriPhysError(
            f"unknown template {arguments.template!r}; available: {', '.join(sorted(cases))}"
        )
    folder = Path(arguments.directory)
    source = Path(__file__).resolve().parents[1] / "benchmarks" / "corpus" / case.suite / case.name
    program = next(iter(case.document.correct))
    files = {
        folder / "contract.yaml": (source / "contract.yaml").read_bytes(),
        folder / "candidate.py": case.sources[program].encode("utf-8"),
    }
    present = [item.name for item in files if item.exists()]
    if present:
        raise VeriPhysError(f"refusing to overwrite {', '.join(present)} in {folder}")
    folder.mkdir(parents=True, exist_ok=True)
    for path, data in files.items():
        path.write_bytes(data)
        say(f"created {path}")
    entry = f"candidate.py:{case.contract.candidate.callable}"
    say(
        "\nThe contract states what is claimed, for which inputs and to which accuracy. Edit it "
        "before you edit the candidate.\n\nNext steps:\n"
        "  veriphys contract validate contract.yaml\n"
        "  veriphys runner build-image\n"
        f"  veriphys run contract.yaml --candidate {entry} --report report.html"
    )
    return 0


def contract_validate(arguments: Namespace) -> int:
    contract = read_contract(arguments.contract)
    found = validate_contract(contract)
    errors = [item for item in found if item.severity == "error"]
    if arguments.json:
        _print_json(
            {
                "valid": not errors,
                "contract_digest": contract_digest(contract),
                "diagnostics": [item.to_dict() for item in found],
            }
        )
        return 4 if errors else 0
    for item in found:
        say(item)
    if errors:
        say(f"\nINVALID: {len(errors)} error(s). No plan can be frozen from this contract.")
        return 4
    say(f"\nVALID: {contract.metadata.id} {contract.metadata.version}")
    say(f"digest {contract_digest(contract)}")
    say("This checks the document. It does not show that the stated physics is right.")
    return 0


def plan(arguments: Namespace) -> int:
    contract = load_contract(arguments.contract)
    frozen = create_plan(contract)
    rows = require_qualified(contract, frozen)
    _write(arguments.out, frozen.to_json())
    say(f"frozen {frozen.plan_digest}")
    say(f"  {len(frozen.obligations)} obligations, {len(frozen.checks)} checks")
    noise = sum(item.check_id.startswith(NOISE_PREFIX) for item in rows)
    say(f"  all {len(rows) - noise} trials with an accurate solution pass")
    say(f"  all {noise} trials with noise as large as the solution fail, as they must")
    say(f"  written to {arguments.out}")
    return 0


# -- judging ------------------------------------------------------------------------------------


def _summary(result: AssuranceResult) -> None:
    report = result.report
    for claim in report.claims:
        note = "" if claim.required else " (optional)"
        say(f"{claim.status:<13} {claim.id}{note}: {claim.statement}")
    undecided: dict[str, list[str]] = {}
    for check in report.checks:
        if check.status not in ("PASS", "FAIL"):
            key = f"{check.status}: {check.reason or check.summary}"
            undecided.setdefault(key, []).append(check.check_id)
    for reason, names in undecided.items():
        say(f"\n{reason}\n  {', '.join(names)}")
    for check in report.checks:
        if check.counterexample is not None:
            say(f"\ncounterexample for {check.obligation_id}: {check.counterexample.summary}")
    say(f"\nOverall: {report.overall_status}")
    say(report.interpretation)
    say(f"Execution: {report.runner['isolation_note']}")
    if report.profile.high_assurance_blockers:
        say("Not high assurance: " + "; ".join(report.profile.high_assurance_blockers) + ".")


def _finish(result: AssuranceResult, arguments: Namespace) -> int:
    _summary(result)
    if result.evidence_path is not None:
        say(f"evidence: {result.evidence_path}")
    if arguments.report:
        _write(arguments.report, EXPORTERS["html"].export(result.report))
        say(f"report: {arguments.report}")
    return result.exit_code


def run_candidate(arguments: Namespace) -> int:
    contract = load_contract(arguments.contract)
    result = run_assurance(
        contract,
        _plan(arguments, contract),
        arguments.candidate,
        image=arguments.image,
        evidence_path=arguments.evidence,
        supplemental=_read(arguments.supplemental) if arguments.supplemental else None,
        mutation=not arguments.no_mutation,
        meta=not arguments.no_meta,
        jobs=arguments.jobs,
    )
    return _finish(result, arguments)


def predictions_export(arguments: Namespace) -> int:
    contract = load_contract(arguments.contract)
    data = export_requests(contract, create_plan(contract))
    _write(arguments.out, data)
    say(f"{len(json.loads(data)['requests'])} requests written to {arguments.out}")
    say("Answer with an .npz file that holds one real array of the given shape per request.")
    return 0


def predictions_judge(arguments: Namespace) -> int:
    contract = load_contract(arguments.contract)
    frozen = _plan(arguments, contract)
    path = Path(arguments.predictions)
    backend, identity = load_predictions(contract, frozen, _read(arguments.predictions), path.name)
    result = assure(
        contract,
        frozen,
        backend,
        identity,
        evidence_path=arguments.evidence,
        supplemental=_read(arguments.supplemental) if arguments.supplemental else None,
        search=False,
        mutation=not arguments.no_mutation,
        meta=not arguments.no_meta,
        jobs=arguments.jobs,
    )
    return _finish(result, arguments)


# -- evidence -----------------------------------------------------------------------------------


def evidence_inspect(arguments: Namespace) -> int:
    capsule = read_capsule(arguments.capsule)
    facts = describe(capsule)
    if arguments.json:
        _print_json({**facts, "files": sorted(capsule.files)})
        return 0
    for key, value in facts.items():
        text = json.dumps(value, ensure_ascii=True) if isinstance(value, dict | list) else value
        say(f"{key.replace('_', ' '):<28} {text}")
    for check in capsule.report.checks:
        say(f"  {check.status:<13} {check.check_id}")
    return 0


def evidence_counterexamples(arguments: Namespace) -> int:
    report = read_capsule(arguments.capsule).report
    checks: list[dict[str, Any]] = []
    for check in report.checks:
        if check.counterexample is None:
            continue
        document = cast(
            "dict[str, Any]", check.counterexample.reproduction["supplemental_document"]
        )
        for item in document["checks"]:
            checks.append({**item, "id": f"counterexample_{len(checks)}"})
    if not checks:
        raise ReportError("this capsule contains no counterexample")
    document = {"schema": "veriphys.supplemental", "schema_version": "1.0", "checks": checks}
    _write(arguments.out, canonical_json(document))
    say(f"{len(checks)} counterexample(s) written to {arguments.out}")
    say("Pass the file to 'veriphys run ... --supplemental' to test these inputs again.")
    return 0


def evidence_verify(arguments: Namespace) -> int:
    capsule = read_capsule(arguments.capsule)
    count = len(capsule.files)
    if capsule.plan_rebuilt:
        say(
            f"VERIFIED: {count} files are complete and unchanged, and the report follows from them."
        )
    else:
        version = capsule.report.product_version
        say(f"PARTLY VERIFIED: {count} files are complete and unchanged, but another build of")
        say(f"VeriPhys ({version}) made them. This build cannot tell whether the plan is the one")
        say("that the contract compiles to, or whether the report follows from it. Install that")
        say("build to find out.")
    say(f"capsule {capsule.sha256}")
    say(f"recorded verdict {capsule.report.overall_status}")
    say("The capsule is not signed, so this does not show who made it. Not checked here:")
    for item in NOT_CHECKED:
        say(f"  - {item}")
    return 0 if capsule.plan_rebuilt else 2


def evidence_replay(arguments: Namespace) -> int:
    capsule = read_capsule(arguments.capsule)
    runner = None
    if arguments.candidate:
        source = load_candidate(arguments.candidate)
        if source.digest != capsule.report.candidate.digest:
            raise CapsuleError("this candidate is not the one that the capsule was made from")
        runner = DockerRunner(source, capsule.plan.to_json(), capsule.plan.runner, arguments.image)
    result = replay(capsule, runner)
    what = "reran the candidate" if result.reran_candidate else "judged the stored outputs again"
    say(f"{what}: recorded {result.recorded_status}, now {result.status}")
    if not result.matches:
        for line in result.differences:
            say(f"  {line}")
        raise CapsuleError("the replay does not reproduce the recorded report")
    say("The replay reproduces the recorded report.")
    return EXIT_CODES[result.status]


def report(arguments: Namespace) -> int:
    source = Path(arguments.source)
    document: Report
    if source.suffix == ".vpe":
        document = read_capsule(source).report
    elif source.suffix == ".json":
        document = report_from_json(_read(arguments.source))
    else:
        raise ReportError("the source must be a capsule (.vpe) or a report (.json)")
    _write(arguments.out, EXPORTERS[arguments.format].export(document))
    say(f"recorded verdict {document.overall_status}, written to {arguments.out}")
    return 0


# -- benchmarks and meta-assurance --------------------------------------------------------------


def benchmark_list(_: Namespace) -> int:
    for suite in load_corpus().values():
        say(f"{suite.name} {suite.version}")
        for case in suite.cases:
            counts = f"{len(case.document.correct)} correct programs, {len(case.mutants)} mutants"
            say(f"  {case.name:<22} {counts:<34} {case.contract.metadata.title}")
    return 0


def _progress(item: ProgramResult) -> None:
    mark = "  " if item.as_expected else "!!"
    say(f"{mark} {item.outcome:<21} {item.id}", sys.stderr)


def benchmark_run(arguments: Namespace) -> int:
    if arguments.candidate:
        return _benchmark_candidate(arguments)
    result = run_suite(
        arguments.suite,
        backend=arguments.runner,
        jobs=arguments.jobs,
        case=arguments.case,
        progress=_progress,
    )
    if arguments.out:
        _write(arguments.out, result.to_json())
    facts = result.metrics
    say(f"{result.suite} {result.suite_version}, {len(result.cases)} case(s)")
    say(
        f"  correct programs: {facts['correct_programs']}, "
        f"rejected {facts['correct_programs_rejected']}, "
        f"undecided {facts['correct_programs_undecided']}"
    )
    say(
        f"  mutants: {facts['mutants_killed']} of {facts['mutants_judged']} judged were detected, "
        f"{facts['mutants_excluded']} of {facts['mutants']} excluded"
    )
    for name, count in facts["mutant_outcomes"].items():
        say(f"    {name:<21} {count}")
    say(f"  execution: {result.runner_note}")
    if facts["unexpected"]:
        say(f"  differs from the preregistered outcome: {', '.join(facts['unexpected'])}")
    else:
        say("  every outcome matches the one that was recorded beforehand")
    return 0 if result.all_as_expected else 1


def _benchmark_candidate(arguments: Namespace) -> int:
    corpus = load_corpus()
    if arguments.suite not in corpus:
        raise VeriPhysError(f"unknown suite {arguments.suite!r}; available: {', '.join(corpus)}")
    cases = {case.name: case for case in corpus[arguments.suite].cases}
    name = arguments.case or (next(iter(cases)) if len(cases) == 1 else None)
    if name not in cases:
        raise VeriPhysError(f"choose one case with --case: {', '.join(cases)}")
    contract = cases[name].contract
    result = run_assurance(
        contract, create_plan(contract), arguments.candidate, mutation=False, meta=False
    )
    if arguments.out:
        _write(arguments.out, result.report.to_json())
    _summary(result)
    return result.exit_code


def meta(arguments: Namespace) -> int:
    result = run_meta_suite()
    for item in result.records:
        outcome = "DETECTED" if item.detected else "NOT_DETECTED"
        say(f"{outcome:<13} {item.level} {item.defect}")
    say(f"\n{result.detected} of {result.total} seeded verifier defects were detected.")
    for spot in result.known_blind_spots:
        say(f"known blind spot: {spot}")
    if arguments.out:
        _write(arguments.out, result.model_dump_json(indent=2).encode("utf-8"))
    return 0 if result.detected == result.total else 1


# -- installation -------------------------------------------------------------------------------


def runner_build(_: Namespace) -> int:
    say(f"building {default_image_tag()}", sys.stderr)
    say(build_image())
    return 0


def schema(arguments: Namespace) -> int:
    _print_json(load_schema(arguments.name))
    return 0


def doctor(arguments: Namespace) -> int:
    packages = ("numpy", "scipy", "mpmath", "pydantic", "pint", "pyyaml", "jinja2")
    engine: dict[str, Any] | None = None
    image = None
    problem = None
    try:
        engine = daemon_information()
        image = resolve_image(None)
    except (RunnerError, RunnerUnavailableError) as exc:
        problem = str(exc)
    versions = {name: metadata.version(name) for name in packages}
    facts = {
        "veriphys": __version__,
        "verifier_digest": verifier_digest(),
        "python": platform.python_version(),
        "system": f"{platform.system()} {platform.machine()}",
        "packages": versions,
        "docker": engine,
        "runner_image": image,
        "sandbox_ready": problem is None,
        "problem": problem,
    }
    if arguments.json:
        _print_json(facts)
        return 0 if problem is None else RunnerUnavailableError.exit_code
    say(f"veriphys {__version__}, Python {facts['python']}, {facts['system']}")
    say(f"verifier {facts['verifier_digest']}")
    say("packages " + ", ".join(f"{key} {value}" for key, value in versions.items()))
    if engine is not None:
        say(f"docker   {engine['server_version']}, seccomp active, limits enforced")
    if problem is None:
        say(f"image    {image}\n\nReady to run candidates in the sandbox.")
        return 0
    say(
        f"sandbox  NOT READY: {problem}\n\n"
        "Contracts, plans, evidence, predictions and packaged benchmarks work. "
        "'veriphys run' does not, because it never runs a candidate without the sandbox."
    )
    return RunnerUnavailableError.exit_code
