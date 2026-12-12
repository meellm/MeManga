"""No work runs every frame: the QML has no frame callbacks and no timer
that repeats faster than ten times a second, and a Python hook on a frame
being shown is a one-off that disconnects itself."""

from __future__ import annotations

import ast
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


def _frame_hooks(text):
    """What ``text`` does with ``frameSwapped``: each connect as (slot,
    kept), kept when the returned connection is used rather than dropped;
    the slots disconnected by name; and whether a kept connection is
    removed anywhere (``QObject.disconnect(connection)``)."""
    tree = ast.parse(text)
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    connects, disconnected, removes_connections = [], set(), False
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        owner, method = node.func.value, node.func.attr
        if (isinstance(owner, ast.Attribute) and owner.attr == "frameSwapped"
                and node.args):
            slot = ast.unparse(node.args[0])
            if method == "connect":
                connects.append((slot, not isinstance(parents.get(node), ast.Expr)))
            elif method == "disconnect":
                disconnected.add(slot)
        elif (method == "disconnect" and ast.unparse(owner) == "QObject"
              and len(node.args) == 1):
            removes_connections = True
    return connects, disconnected, removes_connections


def test_a_frame_hook_in_python_disconnects_itself():
    # By its slot, or by the connection it kept.
    for path in sorted(QUICK.rglob("*.py")):
        connects, disconnected, removes = _frame_hooks(path.read_text(encoding="utf-8"))
        for slot, kept in connects:
            assert slot in disconnected or (kept and removes), (path.name, slot)


def test_the_frame_hook_check_reads_both_ways_to_disconnect():
    by_slot = ("w.frameSwapped.connect(self._seen, queued)\n"
               "w.frameSwapped.disconnect(self._seen)\n")
    by_connection = ("self._kept = [w.frameSwapped.connect(self._seen)]\n"
                     "for c in self._kept:\n    QObject.disconnect(c)\n")
    dropped = "w.frameSwapped.connect(self._seen)\nQObject.disconnect(other)\n"
    never = "self._kept = w.frameSwapped.connect(self._seen)\n"
    assert _frame_hooks(by_slot) == ([("self._seen", False)], {"self._seen"}, False)
    assert _frame_hooks(by_connection) == ([("self._seen", True)], set(), True)
    # A dropped connection cannot be removed by a connection; a kept one
    # that nothing removes stays.
    assert _frame_hooks(dropped) == ([("self._seen", False)], set(), True)
    assert _frame_hooks(never) == ([("self._seen", True)], set(), False)
