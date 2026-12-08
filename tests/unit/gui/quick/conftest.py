"""Stand-ins for the background services and a controller built on them,
for the engine-free tests of the Qt Quick interface's core."""

from __future__ import annotations

import pytest


class FakeToasts:
    """Records ``(text, kind)`` in ``shown``."""

    def __init__(self):
        self.shown = []

    def show(self, text, kind="info", **_kw):
        self.shown.append((text, kind))

    def info(self, text, **kw):
        self.show(text, "info", **kw)

    def success(self, text, **kw):
        self.show(text, "success", **kw)

    def warning(self, text, **kw):
        self.show(text, "warning", **kw)

    def error(self, text, **kw):
        self.show(text, "error", **kw)


class FakeWorker:
    """``submit_task`` runs the job at once while ``inline`` (else keeps it
    in ``jobs_submitted``) and returns a token, or None once ``stopped``.
    ``owned_jobs()`` pops the next tuple of ``jobs``; the last one repeats.
    ``stop_downloads`` and ``shutdown`` are recorded in ``calls``;
    ``check_updates`` in ``checks``; ``fetch_cover`` in ``covers``;
    ``download_counts()`` returns ``counts``."""

    def __init__(self, calls=None):
        self.calls = calls if calls is not None else []
        self.inline = True
        self.stopped = False
        self.jobs = [(0, 0)]
        self.jobs_submitted = []
        self.checks = []
        self.covers = []
        self.counts = {"running": 0, "waiting": 0, "held": 0, "paused": False,
                       "listing": 0, "stopped": False}

    def submit_task(self, fn):
        if self.stopped:
            return None
        if self.inline:
            fn()
        else:
            self.jobs_submitted.append(fn)
        return object()

    def check_updates(self, manga, state, config, **kwargs):
        self.checks.append((manga, state, config, kwargs))

    def fetch_cover(self, url, size=(180, 230), cache=None):
        self.covers.append((url, size, cache))

    def download_counts(self):
        return dict(self.counts)

    def owned_jobs(self):
        return self.jobs.pop(0) if len(self.jobs) > 1 else self.jobs[0]

    def stop_downloads(self):
        self.calls.append("stop_downloads")

    def shutdown(self):
        self.calls.append("worker.shutdown")


class FakeNetwork:
    def __init__(self, calls=None):
        self.calls = calls if calls is not None else []
        self.is_online = True

    def start(self):
        self.calls.append("network.start")

    def stop(self):
        self.calls.append("network.stop")

    def force_recheck(self):
        self.calls.append("network.force_recheck")


class FakeTrackers:
    def __init__(self, calls=None):
        self.calls = calls if calls is not None else []
        self.drains = []

    def request_drain(self, reason):
        self.drains.append(reason)
        return True

    def shutdown(self, *args, **kwargs):
        self.calls.append("trackers.shutdown")


@pytest.fixture
def qsettings(tmp_path):
    """Interface settings in a file of the test's own folder."""
    from PySide6.QtCore import QSettings

    return QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)


@pytest.fixture
def calls():
    """The calls of every fake of the ``controller`` fixture, in order."""
    return []


@pytest.fixture
def controller(qapp, config, state, event_bus, calls):
    """An AppController on the real config, state and bus, with fake
    worker, network, trackers and toasts. Shut down after the test."""
    from memanga.gui.quick.core.controller import AppController

    made = AppController(config=config, state=state, events=event_bus,
                         worker=FakeWorker(calls), network=FakeNetwork(calls),
                         trackers=FakeTrackers(calls), toasts=FakeToasts())
    yield made
    made.shutdown()
