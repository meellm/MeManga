"""A keyring that never answers neither hangs the app at exit nor leaves
the password hint unanswered.

At launch with Kindle delivery on, the Kindle & email tab reads whether
an app password is saved, on the background worker's pool. A keyring read that waits for a prompt
nobody answers (a locked Secret Service collection) kept that pool thread
forever, and Python joins pool threads at exit: the process never ended
after its window closed. The child process (keyring_exit_child.py) runs
that read over a keyring that never answers, then shuts down and returns
from main; it must end by itself.

A save waits much longer for the person than a read does. Closing the app
meanwhile must not wait for it, and the password must not be lost.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from memanga.gui.quick.viewmodels import settings_kindle as vm_kindle

CHILD = Path(__file__).with_name("keyring_exit_child.py")
# Start-up, the app's two-second wait for the keyring, then shutdown.
DEADLINE_S = 15


def _text(output) -> str:
    if output is None:
        return ""
    return output.decode("utf-8", "replace") if isinstance(output, bytes) else output


def _lines_of_a_child_that_ends(tmp_path, *mode):
    env = {key: value for key, value in os.environ.items()
           if key not in ("MEMANGA_SMTP_PASSWORD", "MEMANGA_SMTP_PASSWORD_FILE")}
    env["QT_QPA_PLATFORM"] = "offscreen"
    try:
        ended = subprocess.run([sys.executable, str(CHILD), str(tmp_path / "config"), *mode],
                               capture_output=True, timeout=DEADLINE_S, env=env)
    except subprocess.TimeoutExpired as stopped:
        raise AssertionError(
            f"the process did not end within {DEADLINE_S} s: {_text(stopped.stdout)!r} "
            f"{_text(stopped.stderr)[-2000:]!r}") from None
    out, err = _text(ended.stdout), _text(ended.stderr)
    assert ended.returncode == 0, f"{out!r} {err[-2000:]!r}"
    return out.splitlines(), err[-2000:]


def test_an_unanswered_keyring_read_lets_the_process_end(tmp_path):
    lines, err = _lines_of_a_child_that_ends(tmp_path)
    assert lines == ["hint " + vm_kindle.UNREAD_HINT], err


def test_a_save_nobody_answered_lets_the_process_end_and_keeps_the_password(tmp_path):
    lines, err = _lines_of_a_child_that_ends(tmp_path, "save")
    assert lines == ["hint " + vm_kindle.SAVING_HINT, "in the config file True"], err
