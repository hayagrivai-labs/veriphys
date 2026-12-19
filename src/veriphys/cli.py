"""Command-line entry point."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from veriphys import __version__
from veriphys.runner import run_demo


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="veriphys",
        description="Adversarial verification for scientific Python software.",
    )
    parser.add_argument("--version", action="version", version=f"veriphys {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)
    demo = subparsers.add_parser("demo", help="run the analytical ODE and mutation demonstration")
    demo.add_argument("--json", dest="json_path", help="write the complete report to this JSON file")
    demo.add_argument("--quiet", action="store_true", help="print only the final verdict and mutation score")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "demo":
        result = run_demo()
        if args.json_path:
            target = Path(args.json_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        if args.quiet:
            baseline_status = result["baseline"]["status"]
            mutation = result["mutation_testing"]
            print(f"Baseline: {baseline_status}")
            print(f"Mutants detected: {mutation['mutants_detected']}/{mutation['mutants_total']}")
            print(f"Mutation score: {mutation['mutation_score']:.1%}")
        else:
            print(json.dumps(result, indent=2))
        return 0 if result["baseline"]["status"] == "PASS" else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
