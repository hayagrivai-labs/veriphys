# The Docker sandbox

## Setup

```bash
veriphys runner build-image   # needs the network once
veriphys doctor               # exit code 0 when candidates can run
```

The recipe is part of the package (`src/veriphys/runners/image/`). The base image is pinned by digest and NumPy and SciPy by hash. The image carries
the digest of the harness as a label. VeriPhys refuses an image whose harness belongs to another release, and it refuses images that are named by a
mutable tag.

The image contains Python 3.12, NumPy and SciPy. For other packages, build your own image on top of the standard one and pass its digest with
`--image sha256:...`. Labels are inherited, so the harness check still works. You are then responsible for the contents of that image.

## How a batch runs

```text
docker run --network none --user 65532:65532 --read-only --cap-drop ALL
  --security-opt no-new-privileges=true --ipc none
  --cpus C --memory M --memory-swap M --pids-limit 64
  --ulimit nofile=256 --ulimit core=0 --ulimit fsize=64MB
  --tmpfs /scratch:rw,noexec,nosuid,nodev,size=64m
  --log-driver none --pull never
  --mount candidate (read-only) --mount input (read-only) --mount plan (read-only)
  IMAGE job.json candidate/
```

1. VeriPhys copies the candidate's files into a new temporary folder. Symbolic links, special files and trees above 500 files or 20 MB are refused. The
   candidate digest covers exactly these files.
2. The harness starts one forked child per case. A crash or an endless loop loses only that case. After each case the harness, which is process 1 of the
   container, kills everything that is left.
3. Results come back as frames on standard output. The harness writes each frame again from its status, message and array, so a candidate cannot add
   anything else. The candidate's own output goes to a bounded log.
4. The verifier checks type, shape and finiteness of every array. Then the container is removed.

## Limits

`verification.runner` in the contract sets `cpu_limit`, `memory_limit_mb`, `batch_seconds`, `case_seconds` and `max_output_mb`. The schema limits each value.
`network` accepts only `disabled`, and `backend` accepts only `docker`. A batch holds at most `batch_seconds / case_seconds` cases, so slow programs are spread over
several containers.

| What happens | Recorded as |
|---|---|
| wrong shape, complex, not finite, not numeric | `INVALID_OUTPUT`, a `FAIL` of the interface claim |
| exception or early exit | `CANDIDATE_EXCEPTION`, a `FAIL` of the interface claim |
| too slow | `TIMEOUT`, undecided |
| too much memory or output | `RESOURCE_LIMIT`, undecided |
| the module cannot be loaded | `LOAD_ERROR`, undecided |
| Docker fails | `ERROR` |

## Requirements

Linux containers, a seccomp profile, and limits on memory, swap, PIDs and CPU time. VeriPhys asks the engine for these and stops if one is missing. On Windows and macOS use Docker Desktop or another
engine that runs Linux containers. `multiprocessing` with shared memory does not work, because the container has no `/dev/shm`.

## Status of verification

The tests in `tests/security/test_docker.py` run hostile programs in the real sandbox. They run and pass in [CI](https://github.com/hayagrivai-labs/veriphys/actions/workflows/ci.yml) on GitHub's
Ubuntu runners with Docker Engine. The development machine for this release had no working Docker, so CI is the only place where they were executed. Rootless engines, Podman and
Docker Desktop have not been tested.

The first run in CI found a fault that no local test had shown: the engine cannot stop a container whose output nobody reads, and VeriPhys stopped reading while it waited for the
engine. A program that flooded its output could therefore block a run until the timeouts of the Docker commands, and its container stayed behind. This is corrected, and
`test_runners.py` now tests it without Docker as well.
