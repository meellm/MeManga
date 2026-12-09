"""No work runs every frame: the QML has no frame callbacks and no timer
that repeats faster than ten times a second, and a Python hook on a frame
being shown is a one-off that disconnects itself."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
QML = ROOT / "memanga" / "gui" / "qml"
QUICK = ROOT / "memanga" / "gui" / "quick"

# Every frame, or every scene-graph pass.
FRAME_HOOKS = re.compile(r"\bFrameAnimation\b|\bon(?:FrameSwapped|AfterRendering|BeforeRendering"
                         r"|AfterAnimating|BeforeSynchronizing|AfterSynchronizing)\b")
SLOWEST_REPEAT_MS = 100
# "<file>:<line>": why that repeating timer may run faster. None so far.
ALLOWED_FAST_TIMERS: dict[str, str] = {}


def _qml_files():
    return sorted(QML.rglob("*.qml"))


def _blocks(text, type_name):
    """(line, body) of each ``type_name { ... }`` in ``text``."""
    for match in re.finditer(r"\b" + type_name + r"\s*\{", text):
        depth, end = 0, match.end() - 1
        for end in range(match.end() - 1, len(text)):
            depth += {"{": 1, "}": -1}.get(text[end], 0)
            if depth == 0:
                break
        yield text.count("\n", 0, match.start()) + 1, text[match.end():end]


def _timers(path):
    """(where, interval or None, repeats) of each Timer in ``path``; the
    interval is None unless it is a plain number."""
    text = path.read_text(encoding="utf-8")
    for line, body in _blocks(text, "Timer"):
        interval = re.search(r"^\s*interval:\s*(\d+)\s*$", body, re.MULTILINE)
        repeats = re.search(r"^\s*repeat:\s*true\s*$", body, re.MULTILINE) is not None
        yield (f"{path.relative_to(QML).as_posix()}:{line}",
               int(interval.group(1)) if interval else None, repeats)


@pytest.mark.parametrize("path", _qml_files(), ids=lambda p: p.relative_to(QML).as_posix())
def test_no_frame_callbacks(path):
    found = FRAME_HOOKS.findall(path.read_text(encoding="utf-8"))
    assert not found, found


def test_a_repeating_timer_waits_at_least_a_tenth_of_a_second():
    fast = []
    for path in _qml_files():
        for where, interval, repeats in _timers(path):
            if repeats and (interval is None or interval < SLOWEST_REPEAT_MS):
                fast.append(where)
    assert [w for w in fast if w not in ALLOWED_FAST_TIMERS] == []
    assert [w for w in ALLOWED_FAST_TIMERS if w not in fast] == []


def test_the_timer_scan_reads_nested_braces():
    text = ("Item {\n    Timer {\n        interval: 40\n        repeat: true\n"
            "        onTriggered: { if (x) { y() } }\n    }\n"
            "    Timer { interval: root.wait }\n}\n")
    blocks = list(_blocks(text, "Timer"))
    assert [line for line, _body in blocks] == [2, 7]
    assert "repeat: true" in blocks[0][1] and "y() } }" in blocks[0][1]
    assert blocks[1][1].strip() == "interval: root.wait"


def test_a_frame_hook_in_python_disconnects_itself():
    for path in sorted(QUICK.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        connects = re.findall(r"\.frameSwapped\.connect\((\w[\w.]*)", text)
        for slot in connects:
            assert f".frameSwapped.disconnect({slot})" in text, (path.name, slot)
