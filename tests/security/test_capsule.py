"""Capsules are hostile input. Every change must be noticed, and nothing is ever unpacked."""

import io
import json
import zipfile

import pytest
from support import contract_of, edit, judge, program, test_runner, variant

from veriphys.canonical import canonical_json, sha256_bytes
from veriphys.errors import CapsuleError
from veriphys.evidence.capsule import (
    CHECKSUMS,
    CONTRACT,
    EVIDENCE_GRAPH,
    MANIFEST,
    ORACLE_GRAPH,
    PLAN,
    REPORT,
    RUN_INDEX,
    checksum_text,
    derived_report,
    describe,
    pack,
    read_capsule,
    read_members,
)
from veriphys.evidence.graph import evidence_graph
from veriphys.evidence.replay import replay_capsule
from veriphys.planning.models import FrozenPlan
from veriphys.reporting.models import Report, report_from_json

DECAY = "exponential-decay"


@pytest.fixture(scope="module")
def capsule(tmp_path_factory):
    """A capsule of a program that fails, so that there is something to hide."""
    path = tmp_path_factory.mktemp("capsule") / "fail.vpe"
    source = variant(DECAY, "rk4.py", ("k1 = -rate * y", "k1 = -0.9 * rate * y"))
    result = judge(contract_of(DECAY), source, evidence=path)
    assert result.status == "FAIL"
    return path


def archive(members, path, **options):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as target:
        for name, data in members:
            info = name if isinstance(name, zipfile.ZipInfo) else zipfile.ZipInfo(name)
            for key, value in options.items():
                setattr(info, key, value)
            target.writestr(info, data)
    return path


def refused(path, match):
    with pytest.raises(CapsuleError, match=match) as caught:
        read_capsule(path)
    assert caught.value.exit_code == 5


def test_capsule_round_trip_and_replay(capsule):
    first = read_capsule(capsule)
    assert first.report.overall_status == "FAIL" and first.plan_rebuilt
    assert {CONTRACT, PLAN, REPORT, ORACLE_GRAPH, EVIDENCE_GRAPH, RUN_INDEX, MANIFEST,
            CHECKSUMS} <= set(first.files)  # fmt: skip
    result = replay_capsule(capsule)
    assert result.matches and result.status == "FAIL" and not result.reran_candidate


def test_packing_is_deterministic(capsule):
    files = read_members(capsule)
    report = report_from_json(files[REPORT])
    content = {k: v for k, v in files.items() if k not in (MANIFEST, CHECKSUMS)}
    assert pack(content, report) == pack(dict(reversed(content.items())), report)
    assert pack(content, report) == capsule.read_bytes()


def test_capsule_contains_no_local_paths_or_user_names(tmp_path, monkeypatch):
    from pathlib import Path

    for name in ("LOGNAME", "USER", "LNAME", "USERNAME"):  # where Python looks for the user
        monkeypatch.setenv(name, "sentinel-user")
    path = tmp_path / "run.vpe"
    judge(contract_of(DECAY), variant(DECAY, "rk4.py"), evidence=path)
    text = b"".join(read_members(path).values()).lower()
    assert b"sentinel-user" not in text
    for secret in (str(Path.home()), Path.home().as_posix(), str(tmp_path.parent)):
        assert secret.lower().encode() not in text
        assert secret.lower().replace("\\", "\\\\").encode() not in text


# -- archive structure --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    ["../evil.txt", "/etc/passwd", "C:\\evil.txt", "..\\evil.txt", "artifacts/../../evil",
     "runs/batch-0000/../../x", "notes.txt", "CONTRACT/contract.canonical.json",
     "manifest.json\x00.txt"],
)  # fmt: skip
def test_unexpected_names(capsule, tmp_path, name):
    """Item 18 of the adversarial list, and its relatives."""
    members = list(read_members(capsule).items())
    path = archive([*members, ("placeholder", b"x")], tmp_path / "bad.vpe")
    raw = name.encode()
    data = path.read_bytes()
    if len(raw) <= 11:  # patch the stored name, because zipfile would clean it up
        data = data.replace(b"placeholder", raw.ljust(11, b"_"))
        path.write_bytes(data)
    else:
        path = archive([*members, (name, b"x")], tmp_path / "bad2.vpe")
    refused(path, "unexpected member name|duplicate member|not a readable archive")
    assert not (tmp_path / "evil.txt").exists() and not (tmp_path.parent / "evil.txt").exists()


def test_symbolic_links(capsule, tmp_path):
    members = read_members(capsule)
    info = zipfile.ZipInfo(MANIFEST)
    info.external_attr = 0o120777 << 16
    rows = [(k, v) for k, v in members.items() if k != MANIFEST]
    refused(archive([*rows, (info, b"/etc/passwd")], tmp_path / "link.vpe"), "not a regular file")


def test_duplicate_members(capsule, tmp_path):
    rows = list(read_members(capsule).items())
    with pytest.warns(UserWarning, match="Duplicate name"):
        path = archive([*rows, (REPORT, b"{}")], tmp_path / "duplicate.vpe")
    refused(path, "duplicate member")


def test_compressed_members_cannot_be_bombs(capsule, tmp_path):
    path = tmp_path / "bomb.vpe"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as target:
        for name, data in read_members(capsule).items():
            target.writestr(name, b"0" * 30_000_000 if name == RUN_INDEX else data)
    assert path.stat().st_size < 1_000_000
    refused(path, "compressed")


def test_declared_sizes_are_bounded(capsule, tmp_path, monkeypatch):
    import veriphys.evidence.capsule as module

    monkeypatch.setattr(module, "MAX_MEMBER_BYTES", 1000)
    refused(capsule, "too large")
    monkeypatch.setattr(module, "MAX_MEMBERS", 3)
    refused(capsule, "more than 3 members")


@pytest.mark.parametrize("data", [b"", b"PK", b"not a zip at all", b"\x00" * 100])
def test_files_that_are_not_archives(tmp_path, data):
    path = tmp_path / "x.vpe"
    path.write_bytes(data)
    refused(path, "not a readable archive")
    refused(tmp_path / "missing.vpe", "not a readable archive")


def test_truncation_and_single_byte_changes(capsule, tmp_path):
    data = capsule.read_bytes()
    path = tmp_path / "changed.vpe"
    path.write_bytes(data[: len(data) // 2])
    refused(path, "not a readable archive")
    for position in range(40, len(data) - 200, len(data) // 25):
        changed = bytearray(data)
        changed[position] ^= 0x01
        path.write_bytes(changed)
        with pytest.raises(CapsuleError):
            read_capsule(path)


# -- changed content with correct checksums -----------------------------------------------------


def rewritten(capsule, tmp_path, change, *, derive=False):
    """Change the report and recompute every checksum, as a careful forger would.

    With ``derive`` the forger also recomputes every field that follows from others.
    """
    files = read_members(capsule)
    document = json.loads(files[REPORT])
    change(document)
    report = Report.model_validate_json(canonical_json(document))
    if derive:
        original = read_capsule(capsule)
        report = derived_report(original.contract, original.plan, report, original.runs)
    files[REPORT] = canonical_json(report.document())
    files[EVIDENCE_GRAPH] = canonical_json(evidence_graph(report))
    content = {k: v for k, v in files.items() if k not in (MANIFEST, CHECKSUMS)}
    path = tmp_path / "forged.vpe"
    path.write_bytes(pack(content, report))
    return path


def test_plain_edit_breaks_a_checksum(capsule, tmp_path):
    """Item 17 of the adversarial list."""
    files = read_members(capsule)
    files[REPORT] = files[REPORT].replace(b'"overall_status":"FAIL"', b'"overall_status":"PASS"')
    refused(archive(files.items(), tmp_path / "edited.vpe"), f"checksum mismatch for '{REPORT}'")


def test_verdict_must_follow_from_the_checks(capsule, tmp_path):
    path = rewritten(capsule, tmp_path, lambda d: d.update(overall_status="PASS"))
    refused(path, "overall status does not follow")


@pytest.mark.parametrize(
    ("status", "message"),
    [("FAIL", "does not follow from its checks"), ("PASS", "omits the frozen check")],
)
def test_dropped_check(capsule, tmp_path, status, message):
    """Removing a passing check leaves consistent verdicts, so only the plan reveals it."""

    def change(document):
        undecided = {i["id"] for i in document["obligations"] if i["status"] == "INCONCLUSIVE"}
        row = next(
            item
            for item in document["checks"]
            if item["status"] == status and (status == "FAIL" or item["obligation_id"] in undecided)
        )
        document["checks"].remove(row)
        for item in document["obligations"]:
            if row["check_id"] in item["check_ids"]:
                item["check_ids"].remove(row["check_id"])

    refused(rewritten(capsule, tmp_path, change), message)


def test_relaxed_tolerance_in_the_report(capsule, tmp_path):
    def change(document):
        next(i for i in document["checks"] if i["tolerance"])["tolerance"]["absolute"] = 1e9

    refused(rewritten(capsule, tmp_path, change), "changes 'tolerance' of the frozen check")


def test_failure_marked_as_pass_with_its_numbers_intact(capsule, tmp_path):
    def change(document):
        for group in ("checks", "obligations", "claims"):
            for item in document[group]:
                item["status"] = "PASS"
        for item in document["checks"]:
            item["sampling"]["failed"] = 0
            item["reason"] = None
        document["overall_status"] = "PASS"

    refused(rewritten(capsule, tmp_path, change), "exceeds its limit")


def test_consistent_forgery_is_only_found_by_replay(capsule, tmp_path):
    """Checksums cannot stop this. The documentation says so, and replay catches it."""

    def change(document):
        for group in ("checks", "obligations", "claims"):
            for item in document[group]:
                item["status"] = "PASS"
        for item in document["checks"]:
            item["sampling"]["failed"] = 0
            item["reason"] = None
            item["observed"] = 0.0 if item["observed"] is not None else None
            item["counterexample"] = None
        document["overall_status"] = "PASS"

    path = rewritten(capsule, tmp_path, change, derive=True)
    assert read_capsule(path).report.overall_status == "PASS"
    result = replay_capsule(path)
    assert not result.matches and result.status == "FAIL"
    assert result.differences[0] == "overall: recorded PASS, replayed FAIL"


# -- statements around the verdicts -------------------------------------------------------------


def _claims(document):
    for item in document["claims"]:
        item["statement"] = "The program is exact for every input."
        item["scope"] = "all real inputs"


def _profile(document):
    document["profile"].update(high_assurance=True, high_assurance_blockers=[])


def _isolation(document):
    document["profile"]["execution_isolation"] = "docker_container"


@pytest.mark.parametrize(
    ("change", "field"),
    [
        (_claims, "claims"),
        (lambda d: d["contract"].update(title="Certified reactor model"), "contract"),
        (lambda d: d["contract"].update(id="org.other.contract", version="9.9.9"), "contract"),
        (lambda d: d.update(limitations=[]), "limitations"),
        (lambda d: d.update(interpretation="PASS proves correctness."), "interpretation"),
        (_profile, "profile"),
        (_isolation, "profile"),
        (lambda d: d["mutation"].update(killed=50, denominator=50, score=1.0), "mutation"),
        (lambda d: d["meta_assurance"].update(detected=50, total=50), "meta_assurance"),
        (lambda d: d["execution"].update(candidate_runs=10**6), "execution"),
    ],
    ids=["claims", "title", "identity", "limitations", "interpretation", "profile", "isolation",
         "mutation", "meta", "execution"],
)  # fmt: skip
def test_statements_must_follow_from_the_records(capsule, tmp_path, change, field):
    refused(rewritten(capsule, tmp_path, change), f"report field '{field}' does not follow")


def test_a_claim_cannot_change_between_optional_and_required(capsule, tmp_path):
    def change(document):
        document["claims"][-1]["required"] = not document["claims"][-1]["required"]

    refused(rewritten(capsule, tmp_path, change), "disagree about being required")


@pytest.mark.parametrize(
    "values",
    [
        {"predicate": "error is exactly zero"},
        {"summary": "the output is exact"},
        {"unit": "furlong"},
        {"assumptions": ["none"]},
    ],
    ids=lambda values: next(iter(values)),
)
def test_replay_compares_every_field_of_a_check(capsule, tmp_path, values):
    """These texts come from evaluating a check, so only a second evaluation can confirm them."""

    def change(document):
        next(i for i in document["checks"] if i["status"] == "FAIL").update(values)

    result = replay_capsule(rewritten(capsule, tmp_path, change, derive=True))
    assert not result.matches
    assert [f"the recorded {name!r} differs" in result.differences[0] for name in values] == [True]


def test_replay_compares_the_number_of_samples(capsule, tmp_path):
    def change(document):
        for item in document["checks"]:
            item["sampling"].update(planned=10**6, evaluated=10**6, seed=1)

    path = rewritten(capsule, tmp_path, change, derive=True)
    result = replay_capsule(path)
    assert len(result.differences) == len(read_capsule(capsule).report.checks)
    assert all("the recorded 'sampling' differs" in item for item in result.differences)
    # Running the program again is never weaker than judging the stored outputs.
    source = variant(DECAY, "rk4.py", ("k1 = -rate * y", "k1 = -0.9 * rate * y"))
    again = replay_capsule(path, test_runner(source, contract_of(DECAY)))
    assert again.reran_candidate and not again.matches
    assert set(again.differences) == {f"stored outputs: {item}" for item in result.differences}


def test_replay_notices_a_removed_qualification(capsule, tmp_path):
    path = rewritten(capsule, tmp_path, lambda d: d.update(qualification=[]), derive=True)
    result = replay_capsule(path)
    assert not result.matches
    assert "contract qualification: other checks were recorded" in result.differences


def test_a_failure_found_by_search_cannot_be_hidden(tmp_path):
    """The report alone says whether a search was requested, so replay searches as well."""

    def change(document):
        document["verification"]["search"].update(
            enabled=True, required=False, rounds=2, cases_per_round=16
        )
        document["verification"]["sampling"].update(
            explicit_cases=[], boundary_cases=False, quasi_random_cases=0
        )

    contract = edit(contract_of(DECAY), change)
    source = program(
        "import numpy as np\n"
        "def solve(*, parameters, initial_state, t_eval, config):\n"
        "    k = parameters['rate']\n"
        "    f = 0.9 if abs(k - 0.7) > 0.1 else 1.0\n"
        "    return np.array([initial_state[0] * np.exp(-k * f * np.asarray(t_eval))])\n"
    )
    honest = tmp_path / "honest.vpe"
    assert judge(contract, source, evidence=honest, search=True).status == "FAIL"
    quiet = tmp_path / "quiet.vpe"
    assert judge(contract, source, evidence=quiet).status == "PASS"
    report = json.loads(read_members(quiet)[REPORT])

    def hide(document):
        for name in ("checks", "obligations", "claims", "overall_status"):
            document[name] = report[name]
        document["execution"]["search_requested"] = False

    # The stored runs of the search give the forgery away before any check is repeated.
    refused(rewritten(honest, tmp_path, hide, derive=True), "run that no check accounts for")

    def hide_and_account(document):
        conformance = document["checks"][0]
        hide(document)
        document["checks"][0] = conformance

    result = replay_capsule(rewritten(honest, tmp_path, hide_and_account, derive=True))
    assert not result.matches and result.status == "FAIL"
    assert any("a search finds a violation" in item for item in result.differences)
    # A forger who removes those runs as well has made the capsule of a run without a search.
    # That capsule is correct, and running the program again with a search finds the failure.
    result = replay_capsule(quiet, test_runner(source, contract))
    assert not result.matches and result.status == "FAIL"
    assert any("a search finds a violation" in item for item in result.differences)


def test_capsules_of_another_build_are_only_partly_verified(capsule, tmp_path):
    """Another build may plan differently, so its plan and records cannot be derived here."""
    files = read_members(capsule)
    plan = json.loads(files[PLAN])
    plan["planner"]["source_digest"] = "sha256:" + "0" * 64
    plan["plan_digest"] = FrozenPlan.model_validate_json(canonical_json(plan)).content_digest()
    files[PLAN] = FrozenPlan.model_validate_json(canonical_json(plan)).to_json()
    document = json.loads(files[REPORT])
    document.update(plan_digest=plan["plan_digest"], verifier_digest="sha256:" + "0" * 64)
    files[REPORT] = canonical_json(document)
    report = Report.model_validate_json(files[REPORT])
    files[EVIDENCE_GRAPH] = canonical_json(evidence_graph(report))
    content = {k: v for k, v in files.items() if k not in (MANIFEST, CHECKSUMS)}
    path = tmp_path / "foreign.vpe"
    path.write_bytes(pack(content, report))
    other = read_capsule(path)
    assert not other.plan_rebuilt and describe(other)["integrity"] == "PARTLY_VERIFIED"
    assert describe(read_capsule(capsule))["integrity"] == "VERIFIED"
    with pytest.raises(CapsuleError, match="made by another build"):
        replay_capsule(path)


def test_replaced_output_array(capsule, tmp_path):
    files = read_members(capsule)
    report = report_from_json(files[REPORT])
    name = next(key for key in files if key.startswith("artifacts/"))
    other = next(key for key in files if key.startswith("artifacts/") and key != name)
    files[name] = files[other]
    files[CHECKSUMS] = checksum_text({k: v for k, v in files.items() if k != CHECKSUMS})
    refused(archive(files.items(), tmp_path / "swapped.vpe"), "does not match its content")
    content = {k: v for k, v in files.items() if k not in (MANIFEST, CHECKSUMS, name)}
    path = tmp_path / "removed.vpe"
    path.write_bytes(pack(content, report))
    refused(path, "run index is malformed")


def test_contract_and_plan_must_belong_together(capsule, tmp_path):
    files = read_members(capsule)
    report = report_from_json(files[REPORT])
    contract = json.loads(files[CONTRACT])
    contract["verification"]["tolerances"]["decay.reference"]["absolute"] = 1.0
    files[CONTRACT] = canonical_json(contract)
    content = {k: v for k, v in files.items() if k not in (MANIFEST, CHECKSUMS)}
    path = tmp_path / "contract.vpe"
    path.write_bytes(pack(content, report))
    refused(path, "frozen for a different contract")


def test_stored_outputs_are_named_by_content(capsule):
    for name, data in read_members(capsule).items():
        if name.startswith("artifacts/"):
            assert name == f"artifacts/{sha256_bytes(data).removeprefix('sha256:')}.npz"
            with zipfile.ZipFile(io.BytesIO(data)) as inner:
                assert inner.namelist() == ["values.npy"]
