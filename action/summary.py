"""Print a Markdown summary of a VeriPhys report (JSON) for the GitHub job page."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any


def plain(text: object) -> str:
    """Show text from the contract literally: no Markdown, HTML, mentions or line breaks."""
    line = re.sub(r"\s+", " ", str(text))
    return re.sub(r"[^\w\s.,:;()/'%+=-]", lambda found: f"&#{ord(found.group())};", line)


def point(item: dict[str, Any]) -> str:
    values = {**item["parameters"], **{f"initial {k}": v for k, v in item["initial"].items()}}
    return ", ".join(f"{plain(name)} = {value:.6g}" for name, value in values.items())


def summary(report: dict[str, Any]) -> str:
    lines = [
        f"### VeriPhys: {report['overall_status']}",
        "",
        "| Claim | Verdict | Statement |",
        "|---|---|---|",
    ]
    for claim in report["claims"]:
        name = plain(claim["id"]) + ("" if claim["required"] else " (optional)")
        lines.append(f"| {name} | {claim['status']} | {plain(claim['statement'])} |")
    found = [check for check in report["checks"] if check["counterexample"]]
    if found:
        lines += ["", "**Inputs at which a claim fails**", ""]
    for check in found:
        example = check["counterexample"]
        text = f"- {plain(check['claim_id'])}: {point(example['point'])}."
        # A wrong shape or a value that is not finite has no size that can be compared.
        if example["observed"] is not None and example["allowed"] is not None:
            unit = plain(f" {check['unit']}") if check["unit"] else ""
            text += f" Measured {example['observed']:.3g}{unit},"
            text += f" allowed {example['allowed']:.3g}{unit}."
        lines.append(text)
    lines += [
        "",
        "`PASS` covers the stated claims at the tested inputs. It is not a proof.",
        f"Contract `{report['contract']['digest']}`, plan `{report['plan_digest']}`.",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    print(summary(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))))
