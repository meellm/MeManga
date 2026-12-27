"""The process ends soon after the window's run, whatever is still loading.

Python joins every pool thread at exit, so a stuck one held the process long
after the window had closed. Each test runs a child process
(exit_limit_child.py) and looks at how it ended.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
DEADLINE_S = 30


def end_of(*arguments: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONIOENCODING": "utf-8"}
    return subprocess.run([sys.executable, "-m", "tests.unit.gui.exit_limit_child", *arguments], cwd=ROOT, env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=DEADLINE_S)


@pytest.mark.parametrize("code", [0, 3])
def test_a_stuck_thread_does_not_hold_the_process(code):
    ended = end_of("stuck", str(code))
    assert ended.returncode == code, ended.stderr
    assert "hard end" in ended.stderr
    assert "Ending without waiting longer for: stuck_0" in ended.stderr
    assert ended.stdout == "printed before the end\n"


def test_output_that_cannot_be_flushed_does_not_hold_the_process():
    ended = end_of("stuck-silent", "3")
    assert ended.returncode == 3
    assert "hard end" in ended.stderr


def test_nothing_running_ends_by_itself():
    ended = end_of("free")
    assert ended.returncode == 3, ended.stderr
    assert "hard end" not in ended.stderr


def test_a_program_that_goes_on_is_not_ended_while_it_works():
    ended = end_of("goes-on")
    assert ended.returncode == 5, ended.stderr
    assert ended.stdout == "worked on\n"


def test_a_job_that_outlasts_the_shutdown_is_finished_and_saved(tmp_path):
    from memanga.state import State

    ended = end_of("late-job", str(tmp_path))
    assert ended.returncode == 0, ended.stderr
    assert State(tmp_path).is_chapter_read("Late", "7"), ended.stderr
