"""Counts in the interface's sentences: "1 chapter is", "2 chapters are",
never "chapter(s)". The log lines keep "(s)": they are not the interface."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from memanga.gui.counts import plural, verb

ROOT = Path(__file__).resolve().parents[3]
QML = ROOT / "memanga" / "gui" / "qml"
# The Python files that build the texts the user reads with a count.
TEXTS = ("memanga/gui/workers.py", "memanga/gui/quick/core/close.py",
         "memanga/gui/quick/core/controller.py", "memanga/gui/quick/core/admission.py",
         "memanga/gui/quick/viewmodels/downloads.py",
         "memanga/gui/quick/viewmodels/sources.py")
# A word with "(s)" after it ("chapter(s)"); "if (s)" in code is not one.
OPTIONAL_PLURAL = re.compile(r"\w\(s\)")
# The log lines of those files that keep "(s)", by file and text.
LOG_LINES = {
    ("memanga/gui/workers.py",
     "Removed %d download work folder(s) left by an earlier run"),
    ("memanga/gui/workers.py",
     "'%s': %d new chapter(s) (total %d available on primary)"),
    ("memanga/gui/quick/core/controller.py",
     "Closing without waiting longer: %d download(s) and %d job(s) still running"),
    ("memanga/gui/quick/core/controller.py",
     "%d chapter(s) finished downloading while closing; their files are saved but "
     "that was not recorded"),
}


@pytest.mark.parametrize("count, word", [(0, "0 chapters"), (1, "1 chapter"),
                                         (2, "2 chapters")])
def test_plural(count, word):
    assert plural(count, "chapter") == word


@pytest.mark.parametrize("count, word", [(0, "are"), (1, "is"), (2, "are")])
def test_verb(count, word):
    assert verb(count, "is", "are") == word


def _log_calls(tree: ast.AST) -> set[int]:
    """The ids of the nodes inside a ``logger.<level>(...)`` call."""
    inside = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name) and node.func.value.id == "logger"):
            inside.update(id(child) for child in ast.walk(node))
    return inside


def _optional_plurals(path: Path) -> list[tuple[str, bool]]:
    """(text, in a log call) of every string in ``path`` with "(s)" after
    a word (an f-string's literal parts are strings of their own)."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    logged = _log_calls(tree)
    return [(node.value, id(node) in logged) for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
            and OPTIONAL_PLURAL.search(node.value)]


def test_the_texts_say_no_optional_plural():
    found = [(relative, text, logged) for relative in TEXTS
             for text, logged in _optional_plurals(ROOT / relative)]
    assert [hit for hit in found if not hit[2]] == []
    assert {(relative, text) for relative, text, _logged in found} == LOG_LINES


def test_the_scan_finds_a_text_and_spares_a_log_line(tmp_path):
    sample = tmp_path / "sample.py"
    sample.write_text('import logging\nlogger = logging.getLogger("x")\n'
                      'logger.info("%d file(s) left", 2)\n'
                      'TEXT = f"{n} row(s) cleared"\n'
                      'if (s): pass\n', encoding="utf-8")
    assert set(_optional_plurals(sample)) == {("%d file(s) left", True),
                                              (" row(s) cleared", False)}


def test_the_qml_says_no_optional_plural():
    files = sorted(path for path in QML.rglob("*")
                   if path.suffix in (".qml", ".js") and "__pycache__" not in path.parts)
    assert len(files) > 50
    found = [f"{path.relative_to(ROOT)}:{number}"
             for path in files
             for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
             if OPTIONAL_PLURAL.search(line)]
    assert found == []
