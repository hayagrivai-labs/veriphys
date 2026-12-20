"""The parts of the GitHub Action that do not need a runner. CI runs the whole action."""

import importlib.util

import yaml
from support import EXAMPLES, judge
from test_examples import assert_pinned

from veriphys.runners.candidate import load_candidate
from veriphys.sdk import load_contract

ACTION = EXAMPLES.parent / "action"
spec = importlib.util.spec_from_file_location("action_summary", ACTION / "summary.py")
action_summary = importlib.util.module_from_spec(spec)
spec.loader.exec_module(action_summary)


def report(candidate):
    contract = load_contract(EXAMPLES / "contracts" / "logistic.yaml")
    source = load_candidate(f"{EXAMPLES / 'candidates' / candidate}:solve")
    return judge(contract, source).report.model_dump(mode="json")


def test_summary_of_a_wrong_program_shows_verdict_and_input():
    text = action_summary.summary(report("logistic_fixed_capacity.py"))
    assert text.startswith("### VeriPhys: FAIL\n")
    assert "| reference | FAIL |" in text
    assert "| order (optional) | INCONCLUSIVE |" in text
    row = next(line for line in text.splitlines() if line.startswith("- reference: "))
    assert "capacity = " in row and " kg, allowed " in row


def test_summary_without_a_measured_size():
    document = report("logistic_fixed_capacity.py")
    found = next(item for item in document["checks"] if item["counterexample"])
    found["counterexample"].update(observed=None, allowed=None)
    assert "capacity = " in action_summary.summary(document)


def test_text_of_the_contract_stays_text():
    document = report("logistic_rk4.py")
    document["claims"][0]["statement"] = "a |\n\n# PASS <b>x</b> [l](https://x.org) @team `c` *d*"
    text = action_summary.summary(document)
    row = next(line for line in text.splitlines() if line.startswith("| candidate.interface"))
    assert row.count("|") == 4
    assert not set("<>[]@`*#") & set(row.replace("&#", ""))


def test_inputs_reach_the_shell_only_as_variables():
    document = yaml.safe_load((ACTION / "action.yml").read_text(encoding="utf-8"))
    for step in document["runs"]["steps"]:
        assert "${{" not in step.get("run", "")
        if "uses" in step:
            assert_pinned(step["uses"])
