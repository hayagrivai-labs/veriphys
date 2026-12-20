"""The files in ``examples/`` and the commands in the documentation work as described."""

import subprocess
import sys

import pytest
import yaml
from support import EXAMPLES, checks, judge

from veriphys.runners.candidate import load_candidate
from veriphys.sdk import load_contract


def example(name, search=False):
    contract = load_contract(EXAMPLES / "contracts" / "logistic.yaml")
    source = load_candidate(f"{EXAMPLES / 'candidates' / name}:solve")
    return judge(contract, source, search=search).report


def test_correct_example_passes():
    report = example("logistic_rk4.py", search=True)
    assert report.overall_status == "PASS"
    # Optional claims do not change the verdict, but a correct program must satisfy them too.
    assert {item.check_id for item in report.checks if item.status != "PASS"} == set()


def test_wrong_example_fails_away_from_the_nominal_capacity():
    report = example("logistic_fixed_capacity.py")
    assert report.overall_status == "FAIL"
    found = checks(report)["reference.fixed"].counterexample
    assert found is not None
    assert found.point["parameters"]["capacity"] != 3.0


@pytest.mark.parametrize("script", ["check_docs.py", "check_release.py"])
def test_repository_scripts_pass(script):
    path = EXAMPLES.parent / "scripts" / script
    done = subprocess.run([sys.executable, str(path)], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stdout + done.stderr


# Jobs that need more than the workflow's ``contents: read``. ``id-token`` is the identity for PyPI.
EXTRA_PERMISSIONS = {
    ("release.yml", "build"): {"actions": "read", "contents": "read"},
    ("release.yml", "testpypi"): {"id-token": "write"},
    ("release.yml", "pypi"): {"id-token": "write"},
    ("site.yml", "deploy"): {"id-token": "write", "pages": "write"},
}


def assert_pinned(action):
    assert action == "./action" or len(action.split("@")[1]) == 40, action


def test_workflows_have_no_write_permission_and_pin_actions():
    root = EXAMPLES.parent
    files = [*(root / ".github" / "workflows").glob("*.yml"), EXAMPLES / "ci" / "veriphys.yml"]
    assert len(files) == 5
    for path in files:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert document["permissions"] == {"contents": "read"}, path.name
        for name, job in document["jobs"].items():
            assert job.get("permissions") == EXTRA_PERMISSIONS.get((path.name, name)), name
            assert "timeout-minutes" in job
            if "id-token" in job.get("permissions", {}):
                # Nothing from the repository or the package runs where an upload is possible.
                assert job["environment"]["name"] == {"deploy": "github-pages"}.get(name, name)
                assert not any("run" in step or "checkout" in step["uses"] for step in job["steps"])
            for step in job["steps"]:
                if "uses" in step and "veriphys/action@" not in step["uses"]:
                    assert_pinned(step["uses"])
        # ``on`` is read as the boolean true by YAML 1.1.
        assert "pull_request_target" not in document[True]
