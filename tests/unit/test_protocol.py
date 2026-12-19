"""Bytes from a candidate process are hostile."""

import io
import json
import re
import struct
import zipfile

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from support import contract_of

from veriphys.problems import build_problem
from veriphys.runners import harness
from veriphys.runners.process import ProcessResult, batch_log, decode_outcomes, stream_limit
from veriphys.runners.protocol import (
    FRAME_MAGIC,
    ProtocolError,
    check_output,
    clean_text,
    parse_frames,
    read_npy,
    read_npz_array,
    redact,
    write_npz_array,
)


def frame(header, payload: bytes = b"") -> bytes:
    data = header if isinstance(header, bytes) else json.dumps(header).encode()
    return FRAME_MAGIC + struct.pack(">QQ", len(data), len(payload)) + data + payload


def npz(array, name="values.npy", compression=zipfile.ZIP_STORED) -> bytes:
    payload, buffer = io.BytesIO(), io.BytesIO()
    np.save(payload, array, allow_pickle=True)
    with zipfile.ZipFile(buffer, "w", compression) as archive:
        archive.writestr(name, payload.getvalue())
    return buffer.getvalue()


def test_arrays_round_trip_to_identical_bytes():
    values = np.array([[1.0, -0.5], [np.pi, 1e-300]])
    data = write_npz_array(values)
    assert write_npz_array(read_npz_array(data, 10_000)) == data


def test_pickled_objects_are_never_loaded():
    class Payload:
        def __reduce__(self):
            return (pytest.fail, ("a pickle was executed",))

    with pytest.raises(ProtocolError, match="object arrays"):
        read_npz_array(npz(np.array([[Payload()]], dtype=object)), 10_000)


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"not a zip",
        npz(np.zeros((2, 2)), "other.npy"),
        npz(np.zeros((2, 2)), "../values.npy"),
        npz(np.zeros((500, 500))),
        npz(np.zeros((500, 500)), compression=zipfile.ZIP_DEFLATED),
    ],
    ids=["empty", "text", "other-name", "path", "too-large", "compressed"],
)
def test_bad_archives(data):
    with pytest.raises(ProtocolError):
        read_npz_array(data, 10_000)


@pytest.mark.parametrize(
    "method",
    [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED, zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA],
    ids=["stored", "deflate", "bzip2", "lzma"],
)
def test_damaged_archives_never_crash_the_reader(method):
    """Damaged compressed data once raised errors of the decompressors."""
    data = npz(np.linspace(0, 1, 40)[None, :], compression=method)
    if method != zipfile.ZIP_STORED:
        with pytest.raises(ProtocolError, match="compressed"):
            read_npz_array(data, 10_000)
    generator = np.random.default_rng(1)
    for _ in range(1500):
        damaged = bytearray(data)
        for _ in range(generator.integers(1, 5)):
            damaged[generator.integers(len(damaged))] = generator.integers(256)
        try:
            read_npz_array(bytes(damaged), 10_000)
        except ProtocolError:
            continue


def test_encrypted_members_are_refused():
    data = bytearray(npz(np.zeros((1, 5))))
    data[6] |= 1
    data[data.index(b"PK\x01\x02") + 8] |= 1
    with pytest.raises(ProtocolError, match="encrypted"):
        read_npz_array(bytes(data), 10_000)


def test_header_must_match_the_data():
    payload = io.BytesIO()
    np.save(payload, np.zeros((2, 2)))
    raw = payload.getvalue().replace(b"(2, 2)", b"(9, 9)")
    with pytest.raises(ProtocolError, match="does not match"):
        read_npy(raw)
    with pytest.raises(ProtocolError):
        read_npy(payload.getvalue()[:40])


@pytest.mark.parametrize(
    ("array", "reason"),
    [
        (np.zeros((1, 3), dtype=complex), "complex"),
        (np.array([["a", "b", "c"]]), "not a real number type"),
        (np.zeros((1, 3), dtype=bool), "not a real number type"),
        (np.zeros((3, 1)), r"shape \(3, 1\) differs"),
        (np.zeros(3), "shape"),
        (np.array([[0.0, np.nan, 0.0]]), r"not finite at index \(0, 1\)"),
        (np.array([[0.0, 0.0, np.inf]]), r"not finite at index \(0, 2\)"),
    ],
)
def test_outputs_are_checked_without_coercion(array, reason):
    values, message = check_output(array, (1, 3))
    assert values is None
    assert re.search(reason, message)


def test_integer_output_is_accepted_as_real():
    values, message = check_output(np.array([[1, 2, 3]]), (1, 3))
    assert values is not None and values.dtype == np.float64 and message == ""


@given(st.binary(max_size=200))
def test_arbitrary_bytes_never_crash_the_frame_parser(data):
    try:
        parse_frames(data, 1000)
        parse_frames(FRAME_MAGIC + data, 1000)
    except ProtocolError:
        pass


@pytest.mark.parametrize(
    "data",
    [
        b"hello",
        FRAME_MAGIC + struct.pack(">QQ", 2**63, 0),
        FRAME_MAGIC + struct.pack(">QQ", 2, 2**63) + b"{}",
        frame(b"not json"),
        frame(b"[1]"),
        frame(b"[" * 60_000),
        frame(b'{"index": NaN}'),
        frame(b'{"index": Infinity}'),
        frame(b'{"index": ' + b"9" * 5000 + b"}"),
    ],
    ids=["text", "huge-header", "huge-array", "no-json", "list", "deep", "nan", "infinity",
         "long-integer"],
)  # fmt: skip
def test_bad_frames(data):
    with pytest.raises(ProtocolError):
        parse_frames(data, 1000)


def test_incomplete_last_frame_keeps_the_complete_ones():
    data = frame({"a": 1}) + frame({"b": 2}, b"xyz")[:-1]
    assert parse_frames(data, 1000) == [({"a": 1}, b"")]


def decoded(stdout: bytes, *, stopped_by=None, code=0, memory=False):
    problem = build_problem(contract_of("exponential-decay"))
    request = problem.request(problem.nominal(), resolution=5)
    result = ProcessResult(stdout, b"", code, stopped_by)
    return decode_outcomes([request], result, 10_000, memory)


def outcomes(stdout: bytes, **options):
    return decoded(stdout, **options)[0][0]


def test_a_candidate_cannot_replace_the_recorded_environment():
    """The harness sends its description first. Any later one was written by the candidate."""
    begin = {"kind": "begin", "python": "3.12.1", "numpy": "2.3.0", "other": 1}
    forged = {"kind": "begin", "python": "2.7.18", "platform": "certified"}
    good = frame({"index": 0, "status": "OK"}, write_npz_array(np.zeros((1, 5))))
    (item,), environment = decoded(frame(begin) + frame(forged) + good)
    assert item.ok and environment == {"python": "3.12.1", "numpy": "2.3.0"}
    _, environment = decoded(good + frame(forged))
    assert environment == {}


def test_the_recorded_environment_is_short_printable_text():
    begin = {"kind": "begin", "python": "\x1b[2J" + "3" * 900, "variables": ["A", 5, "\x00B"]}
    _, environment = decoded(frame(begin))
    assert len(environment["python"]) <= 100 and "\x1b" not in environment["python"]
    assert all(isinstance(item, str) and item.isprintable() for item in environment["variables"])


@pytest.mark.parametrize(
    "child",
    [
        b"not json",
        b"[1]",
        b'{"index": 0}',
        b'{"index": 0, "status": "PASS", "message": ""}',
        b'{"index": 0, "status": "OK", "message": 5}',
        b'{"index": 0, "status": ["OK"], "message": ""}',
        b"\xff",
    ],
)
def test_the_harness_forwards_only_complete_child_frames(child):
    assert harness.rebuilt(frame(child), 0) is None


def test_the_harness_rebuilds_child_frames():
    """A child answers for its own case only, and nothing else that it writes is forwarded."""
    child = {"index": 7, "status": "OK", "message": "m" * 900, "kind": "begin", "python": "x"}
    ((header, payload),) = parse_frames(harness.rebuilt(frame(child, b"data"), 3), 1000)
    assert header == {"index": 3, "status": "OK", "message": "m" * 500} and payload == b"data"
    failed = {"index": 3, "status": "LOAD_ERROR", "message": ""}
    ((header, payload),) = parse_frames(harness.rebuilt(frame(failed, b"data"), 3), 1000)
    assert header == failed and payload == b""


def test_a_candidate_cannot_send_a_verdict():
    """A forged PASS frame is not part of the protocol, so the case has no result."""
    for status in ("PASS", "NOT_EXECUTED", None, 1):
        item = outcomes(frame({"index": 0, "status": status, "overall_status": "PASS"}))
        assert item.status == "CANDIDATE_EXCEPTION"
        assert item.values is None


@pytest.mark.parametrize("index", [-1, 1, "0", 0.0, True, None])
def test_bad_case_numbers_are_ignored(index):
    good = write_npz_array(np.zeros((1, 5)))
    item = outcomes(frame({"index": index, "status": "OK"}, good))
    assert item.status == "CANDIDATE_EXCEPTION"


def test_missing_results_are_explained():
    assert outcomes(b"", stopped_by="time").status == "TIMEOUT"
    assert outcomes(b"", stopped_by="output").status == "RESOURCE_LIMIT"
    assert outcomes(b"", memory=True).status == "RESOURCE_LIMIT"
    assert outcomes(b"garbage").status == "INVALID_OUTPUT"
    assert "exit code 3" in outcomes(b"", code=3).message


def test_only_the_first_result_of_a_case_counts():
    first, second = write_npz_array(np.zeros((1, 5))), write_npz_array(np.ones((1, 5)))
    item = outcomes(
        frame({"index": 0, "status": "OK"}, first) + frame({"index": 0, "status": "OK"}, second)
    )
    assert item.ok and item.values is not None and item.values.max() == 0


@pytest.mark.parametrize(
    "secret",
    [
        "ghp_" + "a1B2" * 9,
        "github_pat_" + "a1B2c3" * 6,
        "AKIA" + "ABCDEFGH12345678",
        "sk-" + "abcd1234" * 4,
        "password=hunter2",
        "API_KEY: abcdef",
        "-----BEGIN " + "PRIVATE KEY-----\nabc\n-----END " + "PRIVATE KEY-----",
        "-----BEGIN RSA " + "PRIVATE KEY-----\nabc",
        "Authorization: Bearer abc.def.ghi",
        "aws_secret_access_key=abc/def+ghi",
        "https://user:secretword@example.org",
    ],
)
def test_likely_credentials_are_removed_from_logs(secret):
    log = batch_log(ProcessResult(b"", f"before {secret} after".encode(), 0, None), {})
    assert secret not in log.text.decode()
    assert "[REDACTED]" in redact(secret)


def test_messages_are_printable_and_bounded():
    text = clean_text("\x1b[31mred\x00" + "x" * 900)
    assert "\x1b" not in text and "\x00" not in text and len(text) == 500


def test_stream_limit_is_bounded_by_the_policy():
    assert stream_limit(1000, 1_000_000, 5_000_000) == 5_100_000
    assert stream_limit(1, 1000, 5_000_000) == 103_000
