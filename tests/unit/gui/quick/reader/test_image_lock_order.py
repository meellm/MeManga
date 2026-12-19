"""Image reads, scales and paints, and Qt PDF work, on worker threads
(and on the PDF render lane's host thread) never wait for Qt's
signal/slot mutexes while they keep the interpreter lock.

The GUI thread holds two of those mutexes while a model reset fires a
single-shot connection, and waits there for the interpreter lock (Qt asks
the binding for a Python override). A worker that kept the interpreter
lock while it waited for one of them froze the reader for good. Each case
runs in a child process (image_lock_child.py) that holds the whole pool
on its main thread and runs one read on a second thread: a read that
needs a pool mutex stops the child, which is then killed.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

CHILD = Path(__file__).with_name("image_lock_child.py")
# A read that needs no pool mutex ends at once; the child's start-up is
# most of this.
DEADLINE_S = 20
# The control read must still be stuck by then.
CONTROL_S = 6


def _text(output) -> str:
    if output is None:
        return ""
    return output.decode("utf-8", "replace") if isinstance(output, bytes) else output


def _run(case: str, folder: Path, timeout: float) -> tuple[int | None, str, str]:
    """(exit code or None when killed at *timeout*, stdout, stderr)."""
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    try:
        ended = subprocess.run([sys.executable, str(CHILD), case, str(folder)],
                               capture_output=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired as stopped:
        return None, _text(stopped.stdout), _text(stopped.stderr)
    return ended.returncode, _text(ended.stdout), _text(ended.stderr)


# Work that must be stuck while the locks are held: a reader that probes
# the content (as every reader once did), and the scale and paint cases
# without the application's warm-up (Qt then builds its GUI thread pool
# or its paint engine on the worker), and the PDF page renderer made off
# the GUI thread (its constructor connects; the lane's host thread once
# made it). Each shows the hold reaches what the matching case below
# checks.
CONTROLS = ["control", "scale-cold", "paint-cold", "pdf-renderer-cold"]


@pytest.mark.parametrize("case", CONTROLS)
def test_the_harness_holds_qt_s_locks(tmp_path, case):
    # If one ends, the harness no longer holds Qt's locks for that work on
    # this Qt: renew it, never skip it.
    code, out, err = _run(case, tmp_path, CONTROL_S)
    assert out.splitlines()[:1] == ["armed"], f"the harness did not arm: {out!r} {err[-2000:]!r}"
    assert code is None, (f"the harness no longer holds Qt's locks: {case} ended while they "
                          f"were held ({out!r})")


EXPECTED = {
    "index": lambda result: (
        {"jpeg", "png", "gif"} <= set(result)
        and all(size == [30, 20] for size in result.values())),
    "decode": lambda result: result == {"buffer": [30, 20], "file": [30, 20]},
    "cover": lambda result: result == {"cover": [120, 180]},
    "scale": lambda result: result == {"page": [400, 600], "rgb": [400, 600],
                                       "converted": [1000, 1500], "cover": [120, 180]},
    "paint": lambda result: result == {"white": [800, 1200], "placeholder": [120, 180],
                                       "saved": True},
    # Qt PDF documents take no pool mutex: sized at 150 dpi (60 x 40 pt),
    # rendered from the file and from a buffer.
    "pdf-index": lambda result: result == {"index": [125, 83]},
    "pdf-inline": lambda result: result == {"file": [60, 40], "buffer": [60, 40]},
    # The lane's host thread starts a job without making the renderer.
    "pdf-lane": lambda result: result == {"requested": 1},
}


@pytest.mark.parametrize("case", sorted(EXPECTED))
def test_a_worker_reads_images_while_qt_s_locks_are_held(tmp_path, case):
    code, out, err = _run(case, tmp_path, DEADLINE_S)
    assert code is not None, (f"the {case} work waited for Qt's locks keeping the interpreter "
                              f"lock (the reader freeze): {out!r}")
    lines = out.splitlines()
    assert code == 0 and lines[:1] == ["armed"], f"{lines!r} {err[-2000:]!r}"
    # Ended while the pool was still held: it needed none of its mutexes.
    assert lines[-1] == "held", lines
    (done,) = [line for line in lines if line.startswith("done ")]
    assert EXPECTED[case](json.loads(done[len("done "):])), done
