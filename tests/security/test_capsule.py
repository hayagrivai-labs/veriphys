"""Capsules are hostile input. Every change must be noticed, and nothing is ever unpacked."""

import io
import json
import zipfile

import pytest
from support import contract_of, judge, variant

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
    pack,
    read_capsule,
    read_members,
)
from veriphys.evidence.graph import evidence_graph
from veriphys.evidence.replay import replay_capsule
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


def test_capsule_contains_no_local_paths_or_user_names(capsule, tmp_path):
    import getpass
    from pathlib import Path

    text = b"".join(read_members(capsule).values()).lower()
    for secret in (str(Path.home()), Path.home().as_posix(), str(tmp_path.parent)):
        assert secret.lower().encode() not in text
        assert secret.lower().replace("\\", "\\\\").encode() not in text
    if len(getpass.getuser()) > 4:
        assert getpass.getuser().lower().encode() not in text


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
    refused(path, "")
    for position in range(40, len(data) - 200, len(data) // 25):
        changed = bytearray(data)
        changed[position] ^= 0x01
        path.write_bytes(changed)
        with pytest.raises(CapsuleError):
            read_capsule(path)


# -- changed content with correct checksums -----------------------------------------------------


def rewritten(capsule, tmp_path, change, *, graph=True):
    """Change the report and recompute every checksum, as a careful forger would."""
    files = read_members(capsule)
    document = json.loads(files[REPORT])
    change(document)
    files[REPORT] = canonical_json(document)
    report = Report.model_validate_json(files[REPORT])  # a forger does not check consistency
    if graph:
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

    path = rewritten(capsule, tmp_path, change)
    assert read_capsule(path).report.overall_status == "PASS"
    result = replay_capsule(path)
    assert not result.matches and result.status == "FAIL"
    assert result.differences[0] == "overall: recorded PASS, replayed FAIL"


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
