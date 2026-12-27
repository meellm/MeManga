"""Stand-ins for the background services and a controller built on them,
for the engine-free tests of the Qt Quick interface's core."""

from __future__ import annotations

import threading

import pytest


class FakeToasts:
    """Records ``(text, kind)`` in ``shown`` and, for each, ``(action_label,
    action)`` in ``actions`` and its ``on_close`` (or None) in
    ``on_closes``; ``leave()`` ends the last toast as a timeout would."""

    def __init__(self):
        self.shown = []
        self.actions = []
        self.on_closes = []

    def show(self, text, kind="info", action_label="", action=None, on_close=None, **_kw):
        self.shown.append((text, kind))
        self.actions.append((action_label, action))
        self.on_closes.append(on_close)

    def act(self, index=-1):
        """A toast's action runs (its on_close then never does)."""
        self.on_closes[index] = None
        self.actions[index][1]()

    def leave(self, index=-1):
        """A toast leaves without its action."""
        on_close, self.on_closes[index] = self.on_closes[index], None
        if on_close is not None:
            on_close()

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
    in ``jobs_submitted``) and returns a token, or None once ``stopped``;
    ``submit_waiting`` does the same and counts in ``waiting``.
    ``owned_jobs()`` pops the next tuple of ``jobs``; the last one repeats.
    ``stop_downloads`` and ``shutdown`` are recorded in ``calls``;
    ``check_updates`` in ``checks``; ``fetch_cover`` in ``covers``;
    ``download_counts()`` returns ``counts``. ``search_manga`` records
    ``(query, sources)`` in ``searches`` and its channel in
    ``search_channels``, and returns the next seq (or ``search_answer``
    when set); ``cancel_search`` records its channel in
    ``search_cancels``; ``count_chapters`` records ``(source,
    url)`` in ``counts_asked`` and raises while ``counts_fail``.
    ``download_chapter`` records its arguments in ``downloads`` and admits
    nothing (None); ``active_tasks`` maps queued task ids to their cancel
    flags, empty unless a test fills it. ``held`` is what ``held_sources()``
    returns; pause, resume and cancel calls are recorded in ``actions``
    (``cancel_all`` returns ``cancelled``); ``is_pending`` reads
    ``active_tasks``. ``has_unfinished_downloads`` answers from the titles
    in ``unfinished``. ``pending_download_ids`` returns a copy of the task
    ids ``series_tasks`` lists for the title. ``set_max_concurrent_downloads``
    records its value in ``concurrency``."""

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
        self.searches = []
        self.search_channels = []
        self.search_cancels = []
        self.search_seq = 0
        self.search_answer = None
        self.counts_asked = []
        self.counts_fail = False
        self.downloads = []
        self.active_tasks = {}
        self.unfinished = set()
        self.series_tasks = {}
        self.held = {}
        self.actions = []
        self.cancelled = ([], [])
        self.concurrency = []
        self.waiting = 0

    def submit_waiting(self, fn):
        token = self.submit_task(fn)
        self.waiting += token is not None
        return token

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

    def search_manga(self, query, sources, channel="search"):
        self.searches.append((query, list(sources)))
        self.search_channels.append(channel)
        if self.search_answer is not None:
            return self.search_answer
        self.search_seq += 1
        return self.search_seq

    def cancel_search(self, channel="search"):
        self.search_cancels.append(channel)

    def count_chapters(self, source, url):
        self.counts_asked.append((source, url))
        if self.counts_fail:
            raise RuntimeError("count pool gone")

    def download_chapter(self, **kwargs):
        self.downloads.append(kwargs)
        return None

    def download_counts(self):
        return dict(self.counts)

    def held_sources(self):
        return {key: dict(info) for key, info in self.held.items()}

    def is_pending(self, task_id):
        flag = self.active_tasks.get(task_id)
        return flag is not None and not flag.is_set()

    def has_unfinished_downloads(self, title):
        return title in self.unfinished

    def pending_download_ids(self, title):
        return list(self.series_tasks.get(title, []))

    def is_paused(self):
        return bool(self.counts.get("paused"))

    def pause_all(self):
        self.actions.append("pause_all")
        self.counts["paused"] = True

    def resume_all(self):
        self.actions.append("resume_all")
        self.counts["paused"] = False

    def cancel_download(self, task_id):
        self.actions.append(("cancel_download", task_id))

    def cancel_all(self):
        self.actions.append("cancel_all")
        return self.cancelled

    def owned_jobs(self):
        return self.jobs.pop(0) if len(self.jobs) > 1 else self.jobs[0]

    def set_max_concurrent_downloads(self, value):
        self.concurrency.append(value)
        return value

    def stop_downloads(self):
        self.calls.append("stop_downloads")

    def shutdown(self):
        self.calls.append("worker.shutdown")


class FakeNetwork:
    """``set_enabled`` records its value in ``enabled``; the rest go to
    ``calls``."""

    def __init__(self, calls=None):
        self.calls = calls if calls is not None else []
        self.is_online = True
        self.enabled = []

    def start(self):
        self.calls.append("network.start")

    def stop(self):
        self.calls.append("network.stop")

    def force_recheck(self):
        self.calls.append("network.force_recheck")

    def set_enabled(self, enabled):
        self.enabled.append(enabled)


class FakeTrackers:
    """``request_drain`` records its reason in ``drains``; ``take`` pops
    the results a test put in ``mail``."""

    def __init__(self, calls=None):
        self.calls = calls if calls is not None else []
        self.drains = []
        self.mail = {}

    def take(self, rid):
        return self.mail.pop(rid, [])

    def request_drain(self, reason):
        self.drains.append(reason)
        return True

    def shutdown(self, *args, **kwargs):
        self.calls.append("trackers.shutdown")


class FakeNav:
    """The page hooks of ``Nav`` and its requests, recorded in ``calls``."""

    def __init__(self):
        self.page = "library"
        self.mangaKey = ""
        self.hooks = {}
        self.calls = []

    def register(self, page, activate=None, deactivate=None):
        self.hooks[page] = (activate, deactivate)

    def _hook(self, page, which):
        return self.hooks.get(page, (None, None))[which]

    def open(self, key):
        """As ``Nav.openDetail``: leave the page, then activate the series."""
        if self.page != "detail" and self._hook(self.page, 1):
            self._hook(self.page, 1)()
        self.page, self.mangaKey = "detail", key
        if self._hook("detail", 0):
            self._hook("detail", 0)({"mangaKey": key})

    def leave(self, page="library"):
        if self._hook(self.page, 1):
            self._hook(self.page, 1)()
        self.page, self.mangaKey = page, ""

    def back(self):
        self.calls.append(("back",))
        self.leave()

    def openReader(self, key, chapter):
        self.calls.append(("openReader", key, chapter))

    def go(self, page):
        self.calls.append(("go", page))

    def openSettings(self, tab):
        self.calls.append(("openSettings", tab))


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


@pytest.fixture
def keyring_reads(monkeypatch):
    """App-password reads through the keyring gateway: the thread that
    asked, in order. Each answers "keyring-pw"."""
    from memanga import keyring_access
    reads = []

    def get_password(service, key, **kwargs):
        reads.append(threading.current_thread())
        return "keyring-pw"

    monkeypatch.setattr(keyring_access, "get_password", get_password)
    return reads


def email_on(config):
    """Email delivery on, with a Kindle and a sender address."""
    config.set("delivery.mode", "email")
    config.set("email.kindle_email", "reader@kindle.example.invalid")
    config.set("email.sender_email", "sender@example.invalid")
    return config


def read_on_a_thread(reader, reads):
    """Call ``reader`` on a new thread, as the worker does when it sends:
    it gives "keyring-pw", and the one keyring read is that thread's."""
    assert callable(reader)
    found = {}
    thread = threading.Thread(target=lambda: found.update(value=reader()))
    thread.start()
    thread.join(10)
    assert found == {"value": "keyring-pw"}
    assert reads == [thread]
    assert thread is not threading.main_thread()
