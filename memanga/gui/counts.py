"""Counts in the interface's English sentences: "1 chapter is",
"2 chapters are".

Plain functions, no PySide6. The texts are built in Python and shown as
they are (no translation catalogue is loaded), so the singular and the
plural are chosen here instead of through Qt's numerus forms.
"""

from __future__ import annotations


def plural(count: int, word: str) -> str:
    """``count`` and ``word``: "1 chapter", "0 chapters", "2 chapters"."""
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def verb(count: int, one: str, many: str) -> str:
    """``one`` for a count of 1, else ``many``: verb(2, "is", "are")."""
    return one if count == 1 else many
