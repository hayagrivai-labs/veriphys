"""Locate, bound, copy and hash candidate source. Nothing here imports or executes it."""

from __future__ import annotations

import re
import stat
from dataclasses import dataclass
from pathlib import Path

from veriphys.canonical import digest, sha256_bytes
from veriphys.errors import RunnerError

MAX_FILES = 500
MAX_TREE_BYTES = 20_000_000
_IGNORED = {"__pycache__", ".git", ".venv", ".mypy_cache", ".pytest_cache", ".ruff_cache"}
_MODULE = re.compile(r"^[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*$", re.ASCII)
_NAME = re.compile(r"^[A-Za-z_]\w*$", re.ASCII)


@dataclass(frozen=True)
class CandidateSource:
    """An in-memory snapshot of candidate files. The digest covers exactly what will run."""

    label: str
    module: str
    callable: str
    files: dict[str, bytes]

    @property
    def digest(self) -> str:
        """Digest of relative paths, contents and entry point."""
        return digest(
            {
                "module": self.module,
                "callable": self.callable,
                "files": {name: sha256_bytes(data) for name, data in self.files.items()},
            }
        )

    def write_to(self, directory: Path) -> None:
        """Write the snapshot below an empty directory with world-readable permissions."""
        for name, data in sorted(self.files.items()):
            target = directory / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            target.chmod(0o644)
        for folder in [directory, *(item for item in directory.rglob("*") if item.is_dir())]:
            folder.chmod(0o755)


def _read_tree(root: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    total = 0
    stack = [root]
    while stack:
        for item in sorted(stack.pop().iterdir()):
            if item.name in _IGNORED:
                continue
            mode = item.lstat().st_mode
            if stat.S_ISLNK(mode):
                raise RunnerError(f"candidate contains a symbolic link: {item.name}")
            if stat.S_ISDIR(mode):
                stack.append(item)
                continue
            if not stat.S_ISREG(mode):
                raise RunnerError(f"candidate contains a special file: {item.name}")
            total += item.stat().st_size
            if total > MAX_TREE_BYTES or len(files) >= MAX_FILES:
                raise RunnerError(f"candidate exceeds {MAX_FILES} files or {MAX_TREE_BYTES} bytes")
            files[item.relative_to(root).as_posix()] = item.read_bytes()
    return files


def load_candidate(spec: str) -> CandidateSource:
    """Read ``path/to/file.py:function`` or ``directory:package.module:function``."""
    location, separator, name = spec.rpartition(":")
    if not separator or not _NAME.fullmatch(name):
        raise RunnerError("candidate must look like 'file.py:function' or 'dir:module:function'")
    path = Path(location)
    if path.is_file():
        if path.is_symlink() or path.suffix != ".py":
            raise RunnerError("a candidate file must be a regular .py file")
        if path.stat().st_size > MAX_TREE_BYTES:
            raise RunnerError("candidate file is too large")
        if not _NAME.fullmatch(path.stem):
            raise RunnerError("candidate file name must be a valid Python module name")
        return CandidateSource(path.name, path.stem, name, {path.name: path.read_bytes()})
    folder, separator, module = location.rpartition(":")
    root = Path(folder)
    if not separator or not _MODULE.fullmatch(module) or not root.is_dir() or root.is_symlink():
        raise RunnerError(f"candidate {spec!r} was not found")
    files = _read_tree(root)
    base = module.replace(".", "/")
    if f"{base}.py" not in files and f"{base}/__init__.py" not in files:
        raise RunnerError(f"module {module!r} was not found in the candidate directory")
    return CandidateSource(f"{root.name}:{module}", module, name, files)
