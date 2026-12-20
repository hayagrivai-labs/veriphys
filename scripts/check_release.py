"""Check that version, changelog, README, citation, tag and scientific review fit together.

With ``--release``, the published benchmark results must also come from the installed sources.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import yaml

from veriphys import __version__
from veriphys.benchmarks.corpus import load_corpus
from veriphys.planning.planner import verifier_digest

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    problems = []
    if f"## [{__version__}]" not in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"):
        problems.append(f"CHANGELOG.md has no section for {__version__}")
    if f"pip install veriphys=={__version__}\n" not in (ROOT / "README.md").read_text(
        encoding="utf-8"
    ):
        problems.append(f"README.md does not install version {__version__}")
    for name, text in {
        "action/action.yml": f"default: veriphys=={__version__}\n",
        "examples/ci/veriphys.yml": f"veriphys/action@v{__version__}\n",
        "docs/integrations/github-actions.md": f"veriphys/action@v{__version__}\n",
    }.items():
        if text not in (ROOT / name).read_text(encoding="utf-8"):
            problems.append(f"{name} does not use version {__version__}")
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
    if "--release" in sys.argv[1:]:
        for suite in load_corpus():
            file = ROOT / "docs" / "benchmarks" / "results" / f"{suite}.json"
            result = json.loads(file.read_text(encoding="utf-8"))
            if result["verifier_digest"] != verifier_digest():
                problems.append(f"the published results of {suite} come from other sources")
    print("\n".join(problems) or f"{__version__} is consistent")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
