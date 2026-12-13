"""The first run's view-model over a small controller for the dialog
tests (S43): the real config of the test's home, an inline worker, a
probe that finds the browser components missing, an installer whose
result the test sets, and a fake folder picker."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

MISSING = {"browsers": {"status": "ok", "installed": {"firefox": False, "chromium": False}}}


class Worker:
    """Runs each job at once (its result still comes by the bus)."""

    def submit_task(self, fn):
        fn()
        return object()


class Stream:
    def __init__(self):
        self.result = (True, "")

    def __call__(self, *, on_line, cancelled):
        return self.result


@pytest.fixture
def first_run(quick_services, config):
    """Installed before the window is built: ask for it before
    ``quick_window``."""
    from memanga.gui.events import EventBus
    from memanga.gui.quick.core.tasks import Tasks
    from memanga.gui.quick.platform.pickers import FakePickers
    from memanga.gui.quick.viewmodels.browser_install import BrowserInstallViewModel
    from memanga.gui.quick.viewmodels.first_run import FirstRunViewModel

    events = EventBus()
    made = SimpleNamespace(toasts=[], reloads=[], closed=[], stream=Stream(), events=events,
                           pickers=FakePickers(), config=config)
    controller = SimpleNamespace(
        config=config, state=None, events=events, tasks=Tasks(events, Worker()),
        network=SimpleNamespace(is_online=True), notifier=None,
        toast=lambda text, kind="info": made.toasts.append((text, kind)),
        reload=lambda reason="": made.reloads.append(reason))
    quick_services.first_run.close()
    quick_services.browser_install.close()
    made.installer = BrowserInstallViewModel(controller, quick_services.dialogs,
                                             stream=made.stream, probe=lambda: MISSING)
    made.vm = FirstRunViewModel(controller, quick_services.dialogs, made.installer,
                                made.pickers, close_window=lambda: made.closed.append(1))
    quick_services.browser_install = made.installer
    quick_services.first_run = made.vm

    def start():
        made.vm.start()
        events.poll()

    made.start = start
    yield made
    made.vm.close()
    made.installer.close()
    quick_services.dialogs.close_all()
