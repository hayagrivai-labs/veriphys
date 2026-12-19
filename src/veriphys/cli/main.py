"""The ``veriphys`` command. Arguments, exit codes and examples are documented in docs/cli.md."""

from __future__ import annotations

import argparse
import os
import sys
import traceback
from collections.abc import Sequence
from typing import NoReturn

from veriphys._version import __version__
from veriphys.cli.output import say
from veriphys.errors import ContractError, VeriPhysError

USAGE_ERROR = 64

DESCRIPTION = "Claim-scoped assurance for computational science."
EPILOG = (
    "exit codes: 0 PASS, 1 scientific FAIL, 2 INCONCLUSIVE or NOT_RUN, 3 infrastructure error, "
    "4 invalid contract, plan or report, 5 evidence integrity failure, 64 wrong command line"
)


class _Parser(argparse.ArgumentParser):
    """Keeps 2, the default code of argparse, free for INCONCLUSIVE."""

    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        say(f"error: {message}", sys.stderr)
        sys.exit(USAGE_ERROR)


def _positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def build_parser() -> argparse.ArgumentParser:
    """Describe the command line."""
    parser = _Parser(prog="veriphys", description=DESCRIPTION, epilog=EPILOG)
    parser.add_argument(
        "--version",
        action="version",
        version=f"veriphys {__version__} (contract, plan, report and capsule schema 1.0)",
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    item = commands.add_parser("init", help="create a contract and a candidate to start from")
    item.add_argument("directory", nargs="?", default=".", help="where to write the files")
    item.add_argument(
        "--template",
        default="damped-oscillator",
        help="benchmark case to copy, see 'veriphys benchmark list' (default: %(default)s)",
    )
    item.set_defaults(run="init")

    contract = commands.add_parser("contract", help="work with scientific contracts")
    group = contract.add_subparsers(dest="action", required=True, metavar="ACTION")
    item = group.add_parser("validate", help="report problems in a contract")
    item.add_argument("contract", help="contract file (.yaml, .yml or .json)")
    item.add_argument("--json", action="store_true", help="print diagnostics as JSON")
    item.set_defaults(run="contract_validate")

    item = commands.add_parser("plan", help="freeze a verification plan without any candidate")
    item.add_argument("contract", help="contract file")
    item.add_argument("--out", required=True, help="where to write the frozen plan")
    item.set_defaults(run="plan")

    item = commands.add_parser("run", help="run a candidate in the Docker sandbox and judge it")
    item.add_argument("contract", help="contract file")
    item.add_argument(
        "--candidate", required=True, help="'file.py:function' or 'directory:module:function'"
    )
    item.add_argument(
        "--runner", choices=["docker"], default="docker", help="the only runner for candidates"
    )
    item.add_argument("--image", help="runner image digest (default: the image built locally)")
    _judging_options(item)
    item.set_defaults(run="run_candidate")

    predictions = commands.add_parser(
        "predictions", help="judge numbers that a model produced elsewhere; no code is run"
    )
    group = predictions.add_subparsers(dest="action", required=True, metavar="ACTION")
    item = group.add_parser("export", help="write the inputs that the model must be evaluated at")
    item.add_argument("contract", help="contract file")
    item.add_argument("--out", required=True, help="where to write the request list (JSON)")
    item.set_defaults(run="predictions_export")
    item = group.add_parser("judge", help="judge a file of predictions")
    item.add_argument("contract", help="contract file")
    item.add_argument("predictions", help=".npz file with arrays case_00000, case_00001, ...")
    _judging_options(item)
    item.set_defaults(run="predictions_judge")

    evidence = commands.add_parser("evidence", help="work with evidence capsules")
    group = evidence.add_subparsers(dest="action", required=True, metavar="ACTION")
    item = group.add_parser("inspect", help="show what a capsule contains")
    item.add_argument("capsule", help="capsule file (.vpe)")
    item.add_argument("--json", action="store_true", help="print the summary as JSON")
    item.set_defaults(run="evidence_inspect")
    item = group.add_parser("verify", help="check checksums, schemas and cross-references")
    item.add_argument("capsule", help="capsule file (.vpe)")
    item.set_defaults(run="evidence_verify")
    item = group.add_parser("counterexamples", help="export failing inputs as a supplemental file")
    item.add_argument("capsule", help="capsule file (.vpe)")
    item.add_argument("--out", required=True, help="where to write the file (JSON)")
    item.set_defaults(run="evidence_counterexamples")
    item = group.add_parser("replay", help="judge the stored outputs again, or rerun a candidate")
    item.add_argument("capsule", help="capsule file (.vpe)")
    item.add_argument(
        "--candidate", help="rerun this candidate in the sandbox; its digest must match"
    )
    item.add_argument("--image", help="runner image digest")
    item.set_defaults(run="evidence_replay")

    item = commands.add_parser("report", help="render the report of a capsule or a report file")
    item.add_argument("source", help="capsule (.vpe) or report (.json)")
    item.add_argument("--format", choices=["html", "json"], default="html")
    item.add_argument("--out", required=True, help="where to write the report")
    item.set_defaults(run="report")

    benchmark = commands.add_parser("benchmark", help="run the packaged benchmark corpus")
    group = benchmark.add_subparsers(dest="action", required=True, metavar="ACTION")
    item = group.add_parser("list", help="list suites and cases")
    item.set_defaults(run="benchmark_list")
    item = group.add_parser("run", help="evaluate a suite, or one candidate against a case")
    item.add_argument("suite", help="suite name")
    item.add_argument("--case", help="evaluate one case only")
    item.add_argument("--candidate", help="judge this candidate in the sandbox; needs --case")
    item.add_argument(
        "--runner",
        choices=["trusted", "docker"],
        default="trusted",
        help="how packaged programs are executed; 'trusted' is not a sandbox and refuses any "
        "program that is not part of the corpus (default: %(default)s)",
    )
    item.add_argument("--jobs", type=_positive, default=1, help="parallel processes")
    item.add_argument("--out", help="where to write the result (JSON)")
    item.set_defaults(run="benchmark_run")

    item = commands.add_parser("meta", help="seed defects into the verifier and count detections")
    item.add_argument("--out", help="where to write the result (JSON)")
    item.set_defaults(run="meta")

    runner = commands.add_parser("runner", help="manage the sandbox image")
    group = runner.add_subparsers(dest="action", required=True, metavar="ACTION")
    item = group.add_parser("build-image", help="build the pinned runner image (needs network)")
    item.set_defaults(run="runner_build")

    item = commands.add_parser("schema", help="print a JSON Schema")
    item.add_argument(
        "name", choices=["contract", "plan", "report", "supplemental", "benchmark_result"]
    )
    item.set_defaults(run="schema")

    item = commands.add_parser("doctor", help="check the installation and the sandbox")
    item.add_argument("--json", action="store_true", help="print the findings as JSON")
    item.set_defaults(run="doctor")
    return parser


def _judging_options(item: argparse.ArgumentParser) -> None:
    item.add_argument("--plan", help="use this frozen plan (default: compile it from the contract)")
    item.add_argument("--evidence", help="where to write the evidence capsule (.vpe)")
    item.add_argument("--report", help="where to write the HTML report")
    item.add_argument("--supplemental", help="extra points for frozen obligations (JSON)")
    item.add_argument("--no-mutation", action="store_true", help="skip mutation analysis")
    item.add_argument("--no-meta", action="store_true", help="skip the meta-assurance suite")
    item.add_argument(
        "--jobs",
        type=_positive,
        default=min(8, os.cpu_count() or 1),
        help="processes for mutation analysis (default: %(default)s)",
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run one command and return its exit code."""
    for stream in (sys.stdout, sys.stderr):
        # Titles and messages may contain characters that a legacy console cannot encode.
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="replace")
    arguments = build_parser().parse_args(argv)
    from veriphys.cli import commands  # scientific libraries are slow to import

    try:
        code: int = getattr(commands, arguments.run)(arguments)
    except ContractError as exc:
        for item in exc.diagnostics:
            say(item, sys.stderr)
        say(f"error: {exc}", sys.stderr)
        return exc.exit_code
    except VeriPhysError as exc:
        say(f"error: {exc}", sys.stderr)
        return exc.exit_code
    except OSError as exc:
        say(f"error: {exc.strerror}: {exc.filename}", sys.stderr)
        return VeriPhysError.exit_code
    except KeyboardInterrupt:
        say("interrupted", sys.stderr)
        return 130
    except Exception as exc:
        # An uncaught exception would end with 1, which means FAIL.
        say(traceback.format_exc(), sys.stderr)
        say(
            f"internal error: {type(exc).__name__}. This is a defect in VeriPhys and says nothing "
            "about the candidate.",
            sys.stderr,
        )
        return VeriPhysError.exit_code
    return code
