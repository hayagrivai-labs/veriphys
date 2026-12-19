"""Versioned data exchanged between the verifier and a candidate process.

Nothing here can carry a Python object: requests are JSON, results are JSON plus one NPZ array per
case, read with ``allow_pickle=False`` after size checks.
"""

from __future__ import annotations

import io
import json
import math
import re
import struct
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any, Literal

import numpy as np
from numpy.lib import format as npy_format
from numpy.typing import NDArray

from veriphys.canonical import digest

PROTOCOL = "veriphys.runner/1"
FRAME_MAGIC = b"VPHYS1\n"
MAX_HEADER_BYTES = 64_000

FloatArray = NDArray[np.float64]

OutcomeStatus = Literal[
    "OK",
    "INVALID_OUTPUT",
    "CANDIDATE_EXCEPTION",
    "LOAD_ERROR",
    "TIMEOUT",
    "RESOURCE_LIMIT",
    "NOT_EXECUTED",
]


@dataclass(frozen=True)
class ExecutionRequest:
    """One call of the candidate. ``axes`` are the evaluation coordinates, outermost first."""

    adapter: str
    parameters: Mapping[str, float]
    initial_state: tuple[float, ...]
    axes: tuple[tuple[str, tuple[float, ...]], ...]
    config: Mapping[str, bool | int | float | str]
    shape: tuple[int, int]
    replicate: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "adapter": self.adapter,
            "parameters": dict(self.parameters),
            "initial_state": list(self.initial_state),
            "axes": {name: list(values) for name, values in self.axes},
            "config": dict(self.config),
            "shape": list(self.shape),
            "replicate": self.replicate,
        }

    @cached_property
    def digest(self) -> str:
        return digest(self.to_dict())

    def axis(self, name: str) -> tuple[float, ...]:
        return dict(self.axes)[name]


@dataclass(frozen=True)
class ExecutionOutcome:
    """What came back for one request. The candidate cannot express a verdict here."""

    request_digest: str
    status: OutcomeStatus
    values: FloatArray | None = field(default=None, compare=False)
    message: str = ""

    @property
    def ok(self) -> bool:
        return self.status == "OK"


_SECRETS = re.compile(
    r"gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|(?:AKIA|ASIA)[0-9A-Z]{16}|sk-[\w-]{20,}"
    r"|xox[abprs]-[\w-]{10,}|eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{5,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----(?:[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----|[\s\S]*)"
    r"|(?i:\bbearer\s+|\bauthorization\s*:\s*(?:\w+\s+)?)[A-Za-z0-9._~+/=-]{8,}"
    r"|(?i:(?:password|passwd|secret|token|access[_-]?key(?:[_-]?id)?|api[_-]?key)\s*[=:]\s*)\S+"
    r"|(?<=://)[^\s/@:]*:[^\s/@]+(?=@)"
)


def redact(text: str) -> str:
    """Remove text that looks like a credential. This is a precaution, not a guarantee."""
    return _SECRETS.sub("[REDACTED]", text)


def clean_text(text: str, limit: int = 500) -> str:
    """Make candidate-controlled text printable, bounded and free of likely credentials."""
    printable = "".join(char if char.isprintable() else " " for char in redact(text))
    return printable if len(printable) <= limit else printable[: limit - 1] + "…"


class ProtocolError(ValueError):
    """The candidate process produced bytes that do not follow the protocol."""


def read_member(archive: zipfile.ZipFile, member: zipfile.ZipInfo, limit: int) -> bytes:
    """Read at most ``limit + 1`` bytes of a stored member of a hostile archive."""
    if member.compress_type != zipfile.ZIP_STORED:
        raise ProtocolError("compressed arrays are not accepted; write them with numpy.savez")
    if member.flag_bits & 0x1:
        raise ProtocolError("encrypted arrays are not accepted")
    with archive.open(member) as stream:
        return stream.read(limit + 1)


def read_npz_array(data: bytes, max_bytes: int) -> NDArray[Any]:
    """Read exactly one array named ``values`` without trusting any size in the archive."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            members = archive.infolist()
            if [member.filename for member in members] != ["values.npy"]:
                raise ProtocolError("expected exactly one array named 'values'")
            if members[0].file_size > max_bytes:
                raise ProtocolError("array is larger than the output limit")
            raw = read_member(archive, members[0], max_bytes)
    except ProtocolError:
        raise
    except Exception as exc:  # the archive is hostile and zipfile documents no closed list
        raise ProtocolError(f"unreadable NPZ payload: {type(exc).__name__}") from exc
    if len(raw) > max_bytes:
        raise ProtocolError("array is larger than the output limit")
    return read_npy(raw)


def read_npy(raw: bytes) -> NDArray[Any]:
    """Read one NPY payload without pickle, after comparing its header with its length."""
    buffer = io.BytesIO(raw)
    try:
        if npy_format.read_magic(buffer) != (1, 0):
            raise ProtocolError("unsupported NPY version")
        shape, _order, dtype = npy_format.read_array_header_1_0(buffer)
        if dtype.hasobject:
            raise ProtocolError("object arrays are not accepted")
        if dtype.itemsize * math.prod(shape) != len(raw) - buffer.tell():
            raise ProtocolError("array header does not match its data")
        buffer.seek(0)
        return np.asarray(npy_format.read_array(buffer, allow_pickle=False))
    except ProtocolError:
        raise
    except Exception as exc:
        raise ProtocolError(f"unreadable NPY payload: {type(exc).__name__}") from exc


def write_npz_array(values: FloatArray) -> bytes:
    """Serialise one array to a byte-reproducible NPZ."""
    payload = io.BytesIO()
    npy_format.write_array(
        payload, np.ascontiguousarray(values, dtype="<f8"), version=(1, 0), allow_pickle=False
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as archive:
        archive.writestr(zipfile.ZipInfo("values.npy", (1980, 1, 1, 0, 0, 0)), payload.getvalue())
    return buffer.getvalue()


def check_output(raw: NDArray[Any], shape: tuple[int, int]) -> tuple[FloatArray | None, str]:
    """Validate dtype, shape and finiteness. Nothing is coerced silently."""
    if raw.dtype.kind == "c":
        return None, "output is complex, but the contract is real-valued"
    if raw.dtype.kind not in "fiu":
        return None, f"output dtype {raw.dtype} is not a real number type"
    if raw.shape != shape:
        return None, f"output shape {raw.shape} differs from the declared shape {shape}"
    values = np.asarray(raw, dtype=np.float64)
    finite = np.isfinite(values)
    if not bool(finite.all()):
        first = tuple(int(index) for index in np.argwhere(~finite)[0])
        return None, f"output is not finite at index {first}"
    return values, ""


def _reject_constant(name: str) -> Any:
    raise ValueError(f"{name} is not allowed")


def parse_frames(data: bytes, max_array_bytes: int) -> list[tuple[dict[str, Any], bytes]]:
    """Split the result stream into ``(header, npz)`` frames, keeping complete frames only."""
    frames: list[tuple[dict[str, Any], bytes]] = []
    position = 0
    prefix = len(FRAME_MAGIC) + 16
    while position < len(data):
        head = data[position : position + prefix]
        if not head.startswith(FRAME_MAGIC[: len(head)]):
            raise ProtocolError("result stream does not follow the runner protocol")
        if len(head) < prefix:
            break
        header_size, array_size = struct.unpack(">QQ", head[len(FRAME_MAGIC) :])
        if header_size > MAX_HEADER_BYTES or array_size > max_array_bytes:
            raise ProtocolError("result frame is larger than the output limit")
        body = position + prefix
        end = body + header_size + array_size
        if end > len(data):
            break
        try:
            header = json.loads(
                data[body : body + header_size].decode("utf-8"), parse_constant=_reject_constant
            )
        except (UnicodeDecodeError, ValueError, RecursionError) as exc:
            raise ProtocolError("result frame header is not valid JSON") from exc
        if not isinstance(header, dict):
            raise ProtocolError("result frame header is not an object")
        frames.append((header, data[body + header_size : end]))
        position = end
    return frames
