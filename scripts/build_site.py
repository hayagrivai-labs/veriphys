"""Build the website: the start page, the documentation and two example reports.

Usage: ``python scripts/build_site.py --demo DIR --out DIR``. The demo folder needs the capsules
``pass.vpe`` and ``fail.vpe`` of the two solvers in ``examples/``. The numbers on the start page
come from these capsules and from ``docs/benchmarks/results/``, so that none is copied by hand.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from html import escape
from pathlib import Path

from veriphys import __version__, render_html, verify_capsule
from veriphys.reporting.models import Report

ROOT = Path(__file__).resolve().parents[1]
BLOB = "https://github.com/hayagrivai-labs/veriphys/blob/main/"
LINK = re.compile(r"\]\((?![a-z]+:|#)([^)\s#]+)(#[^)\s]*)?\)")


def build_docs(target: Path) -> None:
    """Run Sphinx on a copy of ``docs/`` in which links to other files lead to GitHub."""
    docs = ROOT / "docs"
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "docs"
        shutil.copytree(docs, copy)
        for page in copy.rglob("*.md"):
            source = docs / page.relative_to(copy)

            def link(found: re.Match[str], here: Path = source.parent) -> str:
                file = (here / found[1]).resolve()
                if file.is_relative_to(docs) and file.suffix == ".md":
                    return found[0]
                return f"]({BLOB}{file.relative_to(ROOT).as_posix()}{found[2] or ''})"

            page.write_text(LINK.sub(link, page.read_text(encoding="utf-8")), encoding="utf-8")
        shutil.copy(ROOT / "site" / "docs-index.md", copy / "index.md")
        shutil.copy(ROOT / "site" / "api.md", copy / "api.md")
        command = [sys.executable, "-m", "sphinx", "-W", "--keep-going", "-q", "-b", "html"]
        command += ["-c", str(ROOT / "site"), "-d", str(Path(folder) / "cache")]
        subprocess.run([*command, str(copy), str(target)], check=True)  # noqa: S603


def claims(report: Report) -> str:
    """One table row per claim."""
    rows = []
    for claim in report.claims:
        status = claim.status.replace("_", " ")
        optional = "" if claim.required else " <small>optional</small>"
        rows.append(
            f'<tr><td><span class="verdict {claim.status.lower()}">{escape(status)}</span></td>'
            f'<th scope="row">{escape(claim.id)}{optional}</th>'
            f"<td>{escape(claim.statement)}</td></tr>"
        )
    return "\n".join(rows)


def values(demo: Path) -> dict[str, str]:
    """The text for each ``{{name}}`` on the start page. All of it is HTML."""
    good = verify_capsule(demo / "pass.vpe").report
    failed = verify_capsule(demo / "fail.vpe")
    bad = failed.report
    if (good.overall_status, bad.overall_status) != ("PASS", "FAIL"):
        raise SystemExit("the demo needs a PASS and a FAIL")
    check = next(item for item in bad.checks if item.check_id == "reference.fixed")
    example = check.counterexample
    if example is None:
        raise SystemExit("the failing demo has no counterexample for the reference")
    facts = [
        json.loads(path.read_text(encoding="utf-8"))["metrics"]
        for path in sorted((ROOT / "docs" / "benchmarks" / "results").glob("*.json"))
    ]

    def total(name: str) -> int:
        return sum(item[name] for item in facts)

    contract = (ROOT / "examples" / "contracts" / "logistic.yaml").read_text(encoding="utf-8")
    reference = re.search(r"^  - id: reference\n(?:    .*\n)+", contract, re.MULTILINE)
    limit = re.search(r"^    reference: \{(.*?), norm", contract, re.MULTILINE)
    if reference is None or limit is None:
        raise SystemExit("the example contract has changed")
    claim = [line for line in reference[0].splitlines() if not re.match(r" +(target|appl)", line)]
    correct = total("correct_programs")
    accepted = correct - total("correct_programs_rejected") - total("correct_programs_undecided")
    return {
        "version": escape(__version__),
        "claims_pass": claims(good),
        "claims_fail": claims(bad),
        "capacity": f"{example.point['parameters']['capacity']:g}",
        "observed": f"{example.observed:.4f}",
        "allowed": f"{example.allowed:.7f}",
        "contract": escape("\n".join(claim)),
        "limit": escape(limit[1]),
        "plan": escape(bad.plan_digest[:23]),
        "checks": str(len(failed.plan.checks)),
        "accepted": str(accepted),
        "correct": str(correct),
        "killed": str(total("mutants_killed")),
        "judged": str(total("mutants_judged")),
        "survived": str(total("mutants_judged") - total("mutants_killed")),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--demo", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args()
    if options.out.exists():
        raise SystemExit(f"{options.out} exists; remove it first")

    texts = values(options.demo)
    page = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
    page = re.sub(r"\{\{(\w+)\}\}", lambda found: texts[found[1]], page)
    build_docs(options.out / "docs")
    (options.out / "index.html").write_text(page, encoding="utf-8", newline="\n")
    for name in ("style.css", "page.js", "social.png"):
        shutil.copy(ROOT / "site" / name, options.out / name)
    shutil.copytree(ROOT / "site" / "fonts", options.out / "fonts")
    (options.out / "demo").mkdir()
    for name in ("pass", "fail"):
        capsule = options.demo / f"{name}.vpe"
        shutil.copy(capsule, options.out / "demo" / capsule.name)
        html = render_html(verify_capsule(capsule).report)
        (options.out / "demo" / f"{name}.html").write_text(html, encoding="utf-8", newline="\n")
    print(f"wrote {options.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
