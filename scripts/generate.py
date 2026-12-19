"""Regenerate the corpus manifest and the JSON Schemas. Run with ``--check`` in CI."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from veriphys import schemas
from veriphys.benchmarks.corpus import MANIFEST, ROOT, build_manifest


def outputs() -> dict[Path, dict[str, Any]]:
    """Return each generated file with its current content."""
    files = {ROOT / MANIFEST: build_manifest()}
    for name, schema in schemas.build_schemas().items():
        files[schemas.ROOT / f"{name}.json"] = schema
    return files


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if a file is out of date")
    check = parser.parse_args().check
    stale = []
    for path, document in outputs().items():
        text = json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        if path.is_file() and path.read_text(encoding="utf-8") == text:
            continue
        stale.append(path.name)
        if not check:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
    if stale:
        print(("out of date: " if check else "updated: ") + ", ".join(stale))
    return 1 if check and stale else 0


if __name__ == "__main__":
    sys.exit(main())
