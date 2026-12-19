"""Check that version, changelog, citation, tag and scientific review fit together."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import yaml

from veriphys import __version__
from veriphys.benchmarks.corpus import load_corpus

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    problems = []
    if f"## [{__version__}]" not in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"):
        problems.append(f"CHANGELOG.md has no section for {__version__}")
    citation = yaml.safe_load((ROOT / "CITATION.cff").read_text(encoding="utf-8"))
    if str(citation["version"]) != __version__:
        problems.append(f"CITATION.cff names version {citation['version']}")
    if os.environ.get("GITHUB_REF_TYPE") == "tag":
        tag = os.environ.get("GITHUB_REF_NAME", "")
        if tag != f"v{__version__}":
            problems.append(f"tag {tag} does not match version {__version__}")
    if re.fullmatch(r"\d+\.\d+\.\d+", __version__):
        for suite in load_corpus().values():
            for case in suite.cases:
                states = case.review.model_dump(mode="json")
                if "NOT_REVIEWED" in states.values():
                    problems.append(
                        f"{case.document.id} has no domain review, so {__version__} "
                        "needs a pre-release suffix"
                    )
    print("\n".join(problems) or f"{__version__} is consistent")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
