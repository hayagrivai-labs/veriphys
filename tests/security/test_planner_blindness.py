"""The planner must not be able to see a candidate, by signature, by import and at run time."""

import inspect
import json
import subprocess
import sys
import textwrap

import veriphys
from veriphys.planning.planner import create_plan

FORBIDDEN = ("candidate", "source", "path", "output", "test", "program")


def test_signature_accepts_a_contract_and_nothing_else():
    parameters = inspect.signature(create_plan).parameters
    assert list(parameters) == ["contract"]
    assert parameters["contract"].kind is inspect.Parameter.POSITIONAL_OR_KEYWORD
    assert veriphys.create_plan is create_plan


def test_contract_schema_has_no_place_for_a_candidate_location():
    from veriphys.contracts.models import Candidate

    assert set(Candidate.model_fields) == {"adapter", "callable", "output_units", "config"}


def isolated(code: str, *arguments: str) -> str:
    result = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(code), *arguments],
        capture_output=True, text=True, check=False, timeout=120,
    )  # fmt: skip
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_planner_does_not_import_the_code_that_reads_candidates():
    loaded = json.loads(
        isolated(
            """
            import json, sys
            import veriphys.planning.planner
            print(json.dumps([n for n in sys.modules if n.startswith("veriphys")]))
            """
        )
    )
    for name in ("veriphys.runners.candidate", "veriphys.runners.docker", "veriphys.sdk",
                 "veriphys.assurance.engine", "veriphys.benchmarks.corpus"):  # fmt: skip
        assert name not in loaded


def test_planning_reads_no_file_outside_the_package_and_starts_nothing(tmp_path):
    """An audit hook sees every file that Python code opens, whichever module does it."""
    from support import contract_of

    from veriphys.contracts.digest import canonical_contract

    (tmp_path / "contract.json").write_bytes(canonical_contract(contract_of("exponential-decay")))
    (tmp_path / "candidate.py").write_text("raise SystemExit('executed')", encoding="utf-8")
    out = isolated(
        """
        import json, os, sys
        from pathlib import Path
        os.chdir(sys.argv[1])
        from veriphys.contracts.parser import read_contract
        from veriphys.planning.planner import create_plan
        import veriphys
        contract = read_contract("contract.json")
        events = []
        def hook(event, arguments):
            if event in ("open", "subprocess.Popen", "os.system", "socket.connect", "exec"):
                events.append((event, str(arguments[0])))
        sys.addaudithook(hook)
        create_plan(contract)
        prefixes = [str(Path(veriphys.__file__).parent), sys.prefix, sys.base_prefix]
        outside = [e for e in events if e[0] == "open"
                   and not any(e[1].lower().startswith(p.lower()) for p in prefixes)]
        started = [e for e in events if e[0] in ("subprocess.Popen", "os.system", "socket.connect")]
        print(json.dumps({"outside": outside, "started": started, "opened": len(events)}))
        """,
        str(tmp_path),
    )
    facts = json.loads(out)
    assert facts["outside"] == [] and facts["started"] == []
    assert facts["opened"] > 0  # the hook did observe the planner hashing its own package


def test_verifier_never_imports_the_candidate(tmp_path):
    """Judging a program must not load it into this process."""
    from support import contract_of, judge, variant

    marker = "veriphys_marker_module"
    source = variant(
        "exponential-decay", "rk4.py", ("import math", f"import math\nimport sys\nsys.{marker} = 1")
    )
    result = judge(contract_of("exponential-decay"), source)
    assert result.report.execution["outcomes"].get("OK")
    assert not hasattr(sys, marker)
    assert "candidate" not in sys.modules


def test_package_contains_no_dynamic_execution():
    """No eval, exec, pickle or shell anywhere, and only the harness loads a module by path."""
    import ast
    from pathlib import Path

    root = Path(veriphys.__file__).parent
    for path in root.rglob("*.py"):
        relative = path.relative_to(root).as_posix()
        if relative.startswith("benchmarks/corpus/"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in {"eval", "exec", "compile", "__import__"}, relative
            if isinstance(node, ast.Call):
                for keyword in node.keywords:
                    value = getattr(keyword.value, "value", None)
                    assert (keyword.arg, value) != ("shell", True), relative
                    assert (keyword.arg, value) != ("allow_pickle", True), relative
            if isinstance(node, ast.Import | ast.ImportFrom):
                names = [alias.name for alias in node.names]
                names.append(getattr(node, "module", None) or "")
                for name in names:
                    top = name.split(".")[0]
                    assert top not in {"pickle", "marshal", "shelve", "dill", "joblib"}, relative
                    if top == "importlib" and relative != "runners/harness.py":
                        assert node.module == "importlib" and names[0] == "metadata", relative
                    assert "lambdify" not in name, relative
