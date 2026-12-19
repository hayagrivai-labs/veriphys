"""Runs inside the candidate process. Standard library and NumPy only; never import VeriPhys here.

Usage: ``python -I harness.py JOB_JSON CANDIDATE_DIR``

The result channel is the original standard output. Before candidate code is loaded, file
descriptor 1 is pointed at standard error, so ordinary prints cannot corrupt results. A hostile
candidate can still write to any descriptor it finds. That only lets it choose its own outputs,
which it controls anyway; it cannot express a verdict in this protocol.

With ``"isolation": "fork"`` each case runs in its own forked child with its own time limit, so a
crash or an endless loop in one case does not lose the others.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import select
import signal
import struct
import sys
import time
import traceback
import zipfile

import numpy as np

MAGIC = b"VPHYS1\n"
STATUSES = (
    "OK", "INVALID_OUTPUT", "CANDIDATE_EXCEPTION", "LOAD_ERROR", "TIMEOUT", "RESOURCE_LIMIT",
)  # fmt: skip


def pack(header: dict, array: bytes = b"") -> bytes:
    data = json.dumps(header, allow_nan=False).encode("utf-8")
    return MAGIC + struct.pack(">QQ", len(data), len(array)) + data + array


def write_all(descriptor: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        view = view[os.write(descriptor, view[:65536]) :]


def npz(array: np.ndarray) -> bytes:
    payload = io.BytesIO()
    np.lib.format.write_array(payload, array, version=(1, 0), allow_pickle=False)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as archive:
        archive.writestr("values.npy", payload.getvalue())
    return buffer.getvalue()


def load(candidate_dir: str, module: str, name: str):
    """Import the candidate module by path and return its callable."""
    path = os.path.join(candidate_dir, *module.split(".")) + ".py"
    if not os.path.isfile(path):
        path = os.path.join(candidate_dir, *module.split("."), "__init__.py")
    sys.path.insert(0, candidate_dir)
    spec = importlib.util.spec_from_file_location(module, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load module {module}")
    loaded = importlib.util.module_from_spec(spec)
    sys.modules[module] = loaded
    spec.loader.exec_module(loaded)
    function = getattr(loaded, name)
    if not callable(function):
        raise TypeError(f"{name} is not callable")
    return function


def describe(exc: BaseException) -> str:
    return "".join(traceback.format_exception_only(type(exc), exc)).strip()[:500]


def call(function, request: dict):
    """Call the candidate with exactly the arguments its adapter declares."""
    axes = request["axes"]
    if request["adapter"] == "veriphys.adapter.ode.v1":
        return function(
            parameters=dict(request["parameters"]),
            initial_state=list(request["initial_state"]),
            t_eval=list(axes["t"]),
            config=dict(request["config"]),
        )
    if request["adapter"] == "veriphys.adapter.pde1d.v1":
        return function(
            parameters=dict(request["parameters"]),
            x=list(axes["x"]),
            t=list(axes["t"]),
            config=dict(request["config"]),
        )
    raise ValueError("unknown adapter")


def run_case(job: dict, candidate_dir: str, request: dict, cache: dict) -> bytes:
    """Run one case and return its result frame. Every failure becomes a status."""
    index = request["index"]
    try:
        if "function" not in cache:
            cache["function"] = load(candidate_dir, job["module"], job["callable"])
    except BaseException as exc:
        return pack({"index": index, "status": "LOAD_ERROR", "message": describe(exc)})
    try:
        value = call(cache["function"], request)
        array = np.asarray(value)
    except MemoryError:
        return pack({"index": index, "status": "RESOURCE_LIMIT", "message": "out of memory"})
    except BaseException as exc:
        return pack({"index": index, "status": "CANDIDATE_EXCEPTION", "message": describe(exc)})
    try:
        if array.dtype.hasobject:
            raise TypeError("output is not a numeric array")
        if array.nbytes > job["max_array_bytes"]:
            return pack(
                {"index": index, "status": "RESOURCE_LIMIT", "message": "output array is too large"}
            )
        return pack({"index": index, "status": "OK", "message": ""}, npz(array))
    except BaseException as exc:
        return pack({"index": index, "status": "INVALID_OUTPUT", "message": describe(exc)})


def read_child(descriptor: int, deadline: float, limit: int) -> tuple[bytes, str]:
    """Read one frame. Stop at its declared end, so leftover grandchildren cannot block us."""
    data = bytearray()
    needed = None
    prefix = len(MAGIC) + 16
    while needed is None or len(data) < needed:
        wait = deadline - time.monotonic()
        if wait <= 0 or not select.select([descriptor], [], [], wait)[0]:
            return b"", "TIMEOUT"
        chunk = os.read(descriptor, 65536)
        if not chunk:
            return b"", "DIED"
        data += chunk
        if needed is None and len(data) >= prefix:
            if not data.startswith(MAGIC):
                return b"", "GARBLED"
            header, array = struct.unpack(">QQ", data[len(MAGIC) : prefix])
            needed = prefix + header + array
            if needed > limit:
                return b"", "TOO_LARGE"
    return bytes(data[:needed]), ""


def rebuilt(frame: bytes, index: int) -> bytes | None:
    """Write a child's frame again from its status, message and array only.

    The candidate shares the child process and can write anything there. Nothing else it adds
    leaves the container, and it cannot answer for another case.
    """
    prefix = len(MAGIC) + 16
    size = struct.unpack(">QQ", frame[len(MAGIC) : prefix])[0]
    try:
        header = json.loads(frame[prefix : prefix + size].decode("utf-8"))
        status, message = header["status"], header["message"]
    except (ValueError, RecursionError, KeyError, TypeError):
        return None
    if status not in STATUSES or not isinstance(message, str):
        return None
    array = frame[prefix + size :] if status == "OK" else b""
    return pack({"index": index, "status": status, "message": message[:500]}, array)


def stop_case(child: int) -> int:
    """End a case with everything it started, and return the exit status of its process.

    As process 1 of a container, the harness owns every other process in it. It kills them all,
    including those that left the group of the case, and collects them, because dead processes
    also count towards the process limit of later cases.
    """
    alone = os.getpid() == 1
    try:
        if alone:
            os.kill(-1, signal.SIGKILL)
        else:
            os.killpg(child, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        os.kill(child, signal.SIGKILL)
    except ProcessLookupError:
        pass
    code = os.waitpid(child, 0)[1]
    while alone:
        try:
            os.waitpid(-1, 0)
        except ChildProcessError:
            break
    return code


def run_forked(job: dict, candidate_dir: str, request: dict, results: int) -> bytes:
    """Run one case in a child process group with its own deadline."""
    reader, writer = os.pipe()
    child = os.fork()
    if child == 0:
        try:
            os.setsid()
            os.close(reader)
            os.close(results)
            write_all(writer, run_case(job, candidate_dir, request, {}))
        finally:
            os._exit(0)
    os.close(writer)
    deadline = time.monotonic() + job["case_seconds"]
    data, problem = read_child(reader, deadline, job["max_array_bytes"] + 200_000)
    os.close(reader)
    code = stop_case(child)
    if not problem:
        frame = rebuilt(data, request["index"])
        if frame is not None:
            return frame
        problem = "GARBLED"
    status, message = {
        "TIMEOUT": ("TIMEOUT", f"no result within {job['case_seconds']:g} s"),
        "TOO_LARGE": ("RESOURCE_LIMIT", "output array is too large"),
        "GARBLED": ("CANDIDATE_EXCEPTION", "candidate corrupted its result channel"),
        "DIED": ("CANDIDATE_EXCEPTION", "candidate process ended without a result"),
    }[problem]
    if problem == "DIED" and os.WIFSIGNALED(code):
        number = os.WTERMSIG(code)
        message = f"candidate process was killed by signal {number}"
        if number == signal.SIGKILL:
            status, message = "RESOURCE_LIMIT", message + " (usually the memory limit)"
    return pack({"index": request["index"], "status": status, "message": message})


def main() -> int:
    job_path, candidate_dir = sys.argv[1:3]
    with open(job_path, encoding="utf-8") as handle:
        job = json.load(handle)
    sys.stdout.flush()
    results = os.dup(1)
    os.set_inheritable(results, False)
    os.dup2(2, 1)
    environment = {
        "python": sys.version.split()[0],
        "numpy": np.__version__,
        "platform": sys.platform,
        "variables": sorted(os.environ),
    }
    try:
        import scipy

        environment["scipy"] = scipy.__version__
    except ImportError:
        environment["scipy"] = None
    write_all(results, pack({"kind": "begin", "protocol": job["protocol"], **environment}))
    forked = job["isolation"] == "fork"
    cache: dict = {}
    for request in job["requests"]:
        if forked:
            frame = run_forked(job, candidate_dir, request, results)
        else:
            frame = run_case(job, candidate_dir, request, cache)
        write_all(results, frame)
    write_all(results, pack({"kind": "end"}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
