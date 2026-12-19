"""SciProof and VeriPhys exchange files. SciProof is optional and not a dependency.

``VERIPHYS_SCIPROOF`` may name a ``sciproof`` executable in another environment.
"""

import json
import os
import shutil
import subprocess
import sys

import pytest
from support import contract_of, judge, variant

from veriphys.reporting.models import report_from_json

SCIPROOF = os.environ.get("VERIPHYS_SCIPROOF") or shutil.which("sciproof")
pytestmark = pytest.mark.skipif(SCIPROOF is None, reason="sciproof is not installed")


def sciproof(folder, *arguments):
    return subprocess.run(
        [SCIPROOF, *arguments], cwd=folder, capture_output=True, text=True, timeout=300,
        stdin=subprocess.DEVNULL, check=False,
    )  # fmt: skip


@pytest.mark.parametrize("correct", [True, False])
def test_report_is_captured_and_protected(tmp_path, correct):
    changes = [] if correct else [("-rate", "rate")]
    source = variant("exponential-decay", "closed_form.py", *changes)
    judge(contract_of("exponential-decay"), source, evidence=tmp_path / "run.vpe", search=True)
    done = sciproof(
        tmp_path, "capture", "--name", "decay", "--input", "run.vpe", "--output", "report.json",
        "--claim", "report.json", '$.overall_status == "PASS"', "--",
        sys.executable, "-m", "veriphys", "report", "run.vpe", "--format", "json",
        "--out", "report.json",
    )  # fmt: skip
    assert done.returncode == 0, done.stdout + done.stderr
    report = report_from_json((tmp_path / "report.json").read_bytes())
    assert (report.overall_status == "PASS") == correct
    assert sciproof(tmp_path, "verify", "decay.sciproof.json").returncode == (0 if correct else 1)

    document = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    document["limitations"] = []
    (tmp_path / "report.json").write_text(json.dumps(document), encoding="utf-8")
    changed = sciproof(tmp_path, "verify", "decay.sciproof.json")
    assert changed.returncode == 1 and "modified since capture" in changed.stdout
