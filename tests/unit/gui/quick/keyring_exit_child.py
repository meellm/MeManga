"""Child process of test_keyring_exit.py (not a test module).

Usage: python keyring_exit_child.py <config folder> [save]

Builds the Kindle & email tab's view model over a real background worker
and task runner, with a keyring whose calls never answer (a locked Secret
Service collection whose unlock prompt nobody answers). The tab's attach
starts the saved password's read the way the app does at launch with
Kindle delivery on; the child waits for its answer, closes the tab, shuts the worker down and
returns from main. Output lines:

- "hint <text>": the password hint once the read answered;
- "no answer": the read did not answer within ANSWER_S.

With ``save`` nothing is read: a typed password is saved, and the tab is
closed while the keyring has not answered that write. Output lines:

- "hint <text>": the password hint while the save runs;
- "in the config file <True or False>": after the close, read from disk.

The process must then end by itself. A pool thread still waiting for the
keyring is joined at interpreter exit and holds the process forever: the
parent then kills it. That is the hang this guards against.

The config is written to <config folder> (the test's tmp_path); nothing
else is written.
"""

from __future__ import annotations

import sys
import threading
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[4]
# This folder holds test helpers; the package comes from the checkout.
sys.path[0] = str(ROOT)

import keyring  # noqa: E402 (after the path)
from keyring.backend import KeyringBackend  # noqa: E402
from PySide6.QtCore import QObject, Signal  # noqa: E402

from memanga.config import Config  # noqa: E402
from memanga.gui.events import EventBus  # noqa: E402
from memanga.gui.quick.core.tasks import EVENT, Tasks  # noqa: E402
from memanga.gui.quick.viewmodels.settings_kindle import KindleSettings, kindle  # noqa: E402
from memanga.gui.workers import BackgroundWorker  # noqa: E402

# Far above the app's wait for the keyring; only a read nothing bounds
# runs into it.
ANSWER_S = 10.0
PASSWORD = "made-up-pass"


class SilentKeyring(KeyringBackend):
    """Every call waits for an answer that never comes."""

    priority = 1
    asked = threading.Event()

    def get_password(self, service, username):
        threading.Event().wait()

    def set_password(self, service, username, password):
        self.asked.set()
        threading.Event().wait()

    def delete_password(self, service, username):
        threading.Event().wait()


class Bus(EventBus):
    """The worker's bus; ``answered`` is set once a task's result is in."""

    def __init__(self):
        super().__init__()
        self.answered = threading.Event()

    def publish(self, event_type, data=None):
        super().publish(event_type, data)
        if event_type == EVENT:
            self.answered.set()


class Draft(QObject):
    """The settings page as far as the Kindle tab uses it at attach."""

    changed = Signal()
    fieldFocusRequested = Signal(str)
    mode = "email"
    notice = None

    def draft(self) -> dict:
        return {"delivery_mode": self.mode}

    def secret(self, key: str) -> str:
        return ""

    def register_tab(self, tab: str) -> None:
        pass

    def add_notice(self, notice) -> None:
        self.notice = notice


def _bound_as_the_app_does() -> None:
    try:
        from memanga import keyring_access
    except ImportError:
        return  # a tree without the keyring gateway: nothing bounds the read
    from memanga.gui.quick import launch
    keyring_access.set_default_wait(launch.KEYRING_WAIT_S)


def main() -> None:
    keyring.set_keyring(SilentKeyring())
    _bound_as_the_app_does()
    bus = Bus()
    worker = BackgroundWorker(bus)
    tasks = Tasks(bus, worker)
    controller = SimpleNamespace(config=Config(sys.argv[1]), tasks=tasks)
    draft = Draft()
    saves = sys.argv[2:] == ["save"]
    if saves:
        draft.mode = "local"
    tab = KindleSettings(draft, controller)
    tab.attach()
    if saves:
        kindle.write_password(controller.config, PASSWORD)
        draft.notice(controller.config)
        if not SilentKeyring.asked.wait(ANSWER_S):
            print("the keyring was not asked", flush=True)
        print("hint " + tab.property("passwordHint"), flush=True)
    elif bus.answered.wait(ANSWER_S):
        bus.poll()
        print("hint " + tab.property("passwordHint"), flush=True)
    else:
        print("no answer", flush=True)
    tab.close()
    if saves:
        kept = Config(sys.argv[1]).get("email.app_password") == PASSWORD
        print(f"in the config file {kept}", flush=True)
    tasks.close()
    worker.shutdown()


if __name__ == "__main__":
    main()
