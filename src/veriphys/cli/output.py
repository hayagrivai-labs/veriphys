"""Printing of text that a contract, candidate or capsule may control."""

from __future__ import annotations

import sys
from typing import TextIO


def printable(text: str) -> str:
    """Replace control, escape and direction characters, which could rewrite a terminal."""
    return "".join(char if char.isprintable() or char == "\n" else " " for char in text)


def say(text: object = "", file: TextIO | None = None) -> None:
    """Print one line of text without control characters."""
    print(printable(str(text)), file=file or sys.stdout, flush=True)
