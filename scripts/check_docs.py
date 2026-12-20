"""Check that documentation refers to files, commands and options that exist.

Run ``python scripts/check_docs.py`` in an environment with VeriPhys installed. Web links are
not followed.
"""

from __future__ import annotations

import argparse
import re
import shlex
import sys
from pathlib import Path

from veriphys.cli.main import build_parser

ROOT = Path(__file__).resolve().parents[1]
# PyPI also shows the README, and relative links do not work there.
BLOB = "https://github.com/hayagrivai-labs/veriphys/blob/main/"
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
FENCE = re.compile(r"```(?:bash|sh|text|console)?\n(.*?)```", re.DOTALL)
PATH = re.compile(r"`((?:src|tests|docs|scripts|examples|\.github)/[\w./\-]+)`")


def documents() -> list[Path]:
    folders = [ROOT, *(ROOT / name for name in ("docs", "examples", "action", ".github"))]
    found = {path for folder in folders for path in folder.glob("*.md")}
    found |= {path for folder in folders[1:] for path in folder.rglob("*.md")}
    return sorted(found)


def anchors(path: Path) -> set[str]:
    titles = re.findall(r"^#+ (.+)$", path.read_text(encoding="utf-8"), re.MULTILINE)
    return {re.sub(r"[^\w\- ]", "", title).strip().lower().replace(" ", "-") for title in titles}


def check_links(path: Path, text: str) -> list[str]:
    problems = []
    for target in LINK.findall(text):
        folder, local = path.parent, target
        if target.startswith(BLOB):
            folder, local = ROOT, target.removeprefix(BLOB)
        elif re.match(r"[a-z]+:", target):
            continue
        elif path == ROOT / "README.md" and not target.startswith("#"):
            problems.append(f"relative link {target} does not work on PyPI")
        name, _, anchor = local.partition("#")
        file = (folder / name).resolve() if name else path
        if not file.exists():
            problems.append(f"missing file {target}")
        elif anchor and file.suffix == ".md" and anchor not in anchors(file):
            problems.append(f"missing heading {target}")
    problems += [
        f"missing path {item}" for item in PATH.findall(text) if not (ROOT / item).exists()
    ]
    return problems


def commands(text: str) -> list[list[str]]:
    """``veriphys`` calls inside code blocks, with continued lines joined."""
    found = []
    for block in FENCE.findall(text):
        for line in re.sub(r"\\\n\s*", " ", block).splitlines():
            start = re.search(r"(?:^|-- )veriphys (.+)", line.strip())
            if start and not line.lstrip().startswith("#"):
                found.append(shlex.split(start.group(1), comments=True))
    return found


def check_command(words: list[str]) -> str | None:
    def fail(_self: argparse.ArgumentParser, message: str) -> None:
        raise ValueError(message)

    original = argparse.ArgumentParser.error
    argparse.ArgumentParser.error = fail  # type: ignore[assignment,method-assign]
    try:
        build_parser().parse_args(words)
    except ValueError as exc:
        return f"invalid command 'veriphys {' '.join(words)}': {exc}"
    except SystemExit:  # --version and --help leave this way
        return None
    finally:
        argparse.ArgumentParser.error = original  # type: ignore[method-assign]
    return None


def main() -> int:
    problems, checked = [], 0
    for path in documents():
        text = path.read_text(encoding="utf-8")
        found = check_links(path, text)
        for words in commands(text):
            checked += 1
            error = check_command(words)
            if error:
                found.append(error)
        problems += [f"{path.relative_to(ROOT).as_posix()}: {item}" for item in found]
    print("\n".join(problems) or f"{len(documents())} documents and {checked} commands are fine")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
