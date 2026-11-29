"""The desktop app's tracker service, without a window.

Requests are faked at the requests boundary and tokens live in an
in-memory keyring; both record any call made from a thread other than the
tracker thread, and every test asserts there was none. Ids, titles,
tokens and account values are invented sentinels.
"""

from __future__ import annotations

import io
import json
import logging
import queue
import threading
import time
from datetime import datetime, timezone
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
import requests
from requests.structures import CaseInsensitiveDict

from memanga.config import Config
from memanga.gui import tracker_service as ts
from memanga.gui.events import EventBus
from memanga.gui.tracker_service import TrackerService
from memanga.persist import SaveError
from memanga.state import State
from memanga.trackers import sync, tokens
from memanga.trackers.http import RateLimiter, Transport
from memanga.trackers.model import RemoteEntry, snapshot_record
from memanga.trackers.tokens import Tokens, TokenStore

ACCOUNT_IDS = {"anilist": 616161, "mal": 626262}
ACCOUNT_NAME = "sentinel-app-account"
CIDS = {"anilist": "e" * 32, "mal": "f" * 32}
ANILIST_TOKEN = "sentinel.app.token"
MAL_TOKENS = Tokens("sentinel-app-access", "sentinel-app-refresh")
MAL_CLIENT = "0123456789abcdef0123456789abcdef"
BODY = "sentinel-provider-body"
SENTINELS = (ACCOUNT_NAME, ANILIST_TOKEN, MAL_TOKENS.access, MAL_TOKENS.refresh,
             MAL_CLIENT, BODY, *map(str, ACCOUNT_IDS.values()))
FETCHED = "2026-11-28T10:00:00+00:00"
UPDATED = "2026-11-01T10:00:00+00:00"
CURRENT = {"anilist": "CURRENT", "mal": "reading"}
P6_KEYS = {"reason", "title", "skipped", "error", "pairs", "summary", "next_due"}


@pytest.fixture(autouse=True)
def _guards(monkeypatch):
    def refuse_keyring():
        raise AssertionError("the system keyring was used")

    def refuse_request(self, *args, **kwargs):
        raise AssertionError("a real request was sent")
    monkeypatch.setattr(tokens, "_system_keyring", refuse_keyring)
    monkeypatch.setattr(requests.Session, "request", refuse_request)


def _off_thread(violations):
    thread = threading.current_thread()
    if thread.name != ts.THREAD_NAME or thread is threading.main_thread():
        violations.append(thread.name)


def reply(payload, status=200):
    resp = requests.Response()
    resp.status_code = status
    resp.headers = CaseInsensitiveDict({"Content-Type": "application/json"})
    resp.raw = io.BytesIO(json.dumps(payload).encode())
    return resp


class Keyring:
    def __init__(self):
        self.values = {}
        self.strict = False
        self.calls = 0
        self.violations = []

    def _check(self):
        if self.strict:
            self.calls += 1
            _off_thread(self.violations)

    def get_password(self, service, key):
        self._check()
        return self.values.get((service, key))

    def set_password(self, service, key, value):
        self._check()
        self.values[(service, key)] = value

    def delete_password(self, service, key):
        self._check()
        self.values.pop((service, key), None)


class Remote:
    """Both providers' list entries. ``gate`` holds every request while
    it is clear; ``started`` is set when one arrives."""

    def __init__(self, log):
        self.entries = {}
        self.calls = []
        self.scripted = {}
        self.violations = []
        self.log = log
        self.gate = threading.Event()
        self.gate.set()
        self.started = threading.Event()
        self._lock = threading.Lock()
        self.active = 0
        self.max_active = 0

    def add(self, provider, media_id, status, progress, total=None):
        self.entries[(provider, media_id)] = {"status": status, "progress": progress,
                                              "total": total}

    def request(self, method, url, **kwargs):
        _off_thread(self.violations)
        with self._lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            self.started.set()
            if not self.gate.wait(10):
                raise AssertionError("the test never let the request through")
            return self._answer(method, url, kwargs)
        finally:
            with self._lock:
                self.active -= 1

    def _answer(self, method, url, kwargs):
        parts = urlsplit(url)
        if parts.hostname == "graphql.anilist.co":
            provider = "anilist"
            variables = kwargs["json"]["variables"]
            kind = "save" if "SaveMediaListEntry" in kwargs["json"]["query"] else "entry"
            media_id = variables["mediaId"]
            sent = dict(variables)
        else:
            provider = "mal"
            media_id = int(parts.path.split("/")[3])
            kind = "save" if method == "PATCH" else "entry"
            sent = dict(kwargs.get("data") or {})
        self.calls.append((provider, kind, media_id, sent))
        self.log.append(("request", provider, kind))
        queue_ = self.scripted.get((provider, kind))
        if queue_:
            return queue_.pop(0)
        key = (provider, media_id)
        if kind == "save":
            progress = sent.get("progress", sent.get("num_chapters_read"))
            self.entries[key]["progress"] = int(progress)
        e = self.entries[key]
        if provider == "anilist":
            record = {"id": media_id + 9000, "userId": ACCOUNT_IDS["anilist"],
                      "mediaId": media_id, "status": e["status"],
                      "progress": e["progress"], "updatedAt": 1_700_000_100,
                      "media": {"id": media_id, "type": "MANGA", "chapters": e["total"]}}
            field = "SaveMediaListEntry" if kind == "save" else "MediaList"
            return reply({"data": {field: record}})
        status = {"status": e["status"], "num_chapters_read": e["progress"],
                  "is_rereading": False, "updated_at": UPDATED}
        if kind == "save":
            return reply(status)
        return reply({"id": media_id, "num_chapters": e["total"] or 0,
                      "my_list_status": status})

    def writes(self):
        return [(p, sent) for p, kind, _m, sent in self.calls if kind == "save"]


def series(title, links):
    return {"title": title, "status": "reading", "mode": "manual", "sources": [],
            "trackers": {p: {"id": i} for p, i in links.items()}}


class Folder:
    """A config folder with both trackers connected and a tracker service
    on fakes."""

    def __init__(self, root, manga):
        self.root = root
        self.config = Config(config_dir=root)
        self.config.set("manga", [dict(m) for m in manga])
        self.config.save()
        self.state = State(config_dir=root)
        self.keyring = Keyring()
        self.store = TokenStore(root, keyring=self.keyring)
        for provider in ("anilist", "mal"):
            self.state.trackers.connect_account(
                provider, ACCOUNT_IDS[provider], ACCOUNT_NAME,
                connection_id=CIDS[provider], auth_state="ok")
        self.store.save("anilist", CIDS["anilist"], Tokens(ANILIST_TOKEN))
        self.store.save("mal", CIDS["mal"], MAL_TOKENS)
        self.config.set("trackers.mal.client_id", MAL_CLIENT)
        self.keyring.strict = True
        self.log = []
        self.remote = Remote(self.log)
        self.monitor = SimpleNamespace(is_online=True)
        self.bus = EventBus()
        self.events = []
        self.transports = {p: Transport(p, session=self.remote, limiter=RateLimiter())
                           for p in ("anilist", "mal")}
        self.svc = TrackerService(self.bus, lambda: self.config, lambda: self.state,
                                  network=lambda: self.monitor, token_store=self.store,
                                  transports=self.transports)

    def snap(self, title, provider, media_id, progress, total=None):
        entry = RemoteEntry(provider, media_id, CURRENT[provider], progress, total)
        self.state.trackers.set_snapshot(title, provider, snapshot_record(entry, FETCHED))
        self.state.save()

    def finish(self, title, *labels):
        for label in labels:
            self.state.mark_chapter_read(title, label)
        return self.svc.chapter_finished(title, list(labels))

    def wait(self, count=1, timeout=10):
        """The payloads of the next ``count`` finished jobs."""
        deadline = time.monotonic() + timeout
        found = [d for t, d in self.events if t == ts.EVENT_FINISHED]
        while len(found) < count:
            left = deadline - time.monotonic()
            assert left > 0, "no tracker job finished in time"
            try:
                event = self.bus._queue.get(timeout=left)
            except queue.Empty:
                continue
            self.events.append(event)
            if event[0] == ts.EVENT_FINISHED:
                found.append(event[1])
        return found[-count:]

    def mark(self, title, provider):
        media_id = next(m for m in self.config.get("manga")
                        if m["title"] == title)["trackers"][provider]["id"]
        return State(config_dir=self.root).trackers.get_pending(title, provider, media_id)

    def assert_on_thread(self):
        assert self.remote.violations == [] and self.keyring.violations == []


@pytest.fixture
def folder(tmp_path):
    made = []

    def make(*manga):
        f = Folder(tmp_path, manga)
        made.append(f)
        return f
    yield make
    for f in made:
        f.remote.gate.set()
        f.svc.shutdown(2.0)


@pytest.fixture
def reading(folder):
    """Reading, linked to both trackers, at chapter 40 there."""
    f = folder(series("Reading", {"anilist": 30001, "mal": 40001}))
    f.snap("Reading", "anilist", 30001, 40)
    f.snap("Reading", "mal", 40001, 40)
    f.remote.add("anilist", 30001, "CURRENT", 40)
    f.remote.add("mal", 40001, "reading", 40)
    return f


# ── Completions ─────────────────────────────────────────────────────────

def test_a_completion_never_waits_for_the_network(reading):
    reading.remote.gate.clear()
    start = time.monotonic()
    assert reading.finish("Reading", "41") is True
    assert time.monotonic() - start < 1.0
    assert reading.remote.started.wait(5)  # the request is held on the wire
    assert reading.svc.busy
    reading.remote.gate.set()
    [payload] = reading.wait()
    assert {p["outcome"] for p in payload["pairs"]} == {"sent"}
    reading.assert_on_thread()


def test_the_read_set_and_marks_are_saved_before_the_first_request(reading, monkeypatch):
    real = State.save

    def save(self):
        real(self)
        entry = json.loads((reading.root / "state.json").read_text())["manga"]["Reading"]
        reading.log.append(("save", "41" in entry.get("read_chapters", []),
                            '"pending"' in json.dumps(entry)))
    monkeypatch.setattr(State, "save", save)
    reading.finish("Reading", "41")
    reading.wait()
    first_request = next(i for i, e in enumerate(reading.log) if e[0] == "request")
    assert ("save", True, True) in reading.log[:first_request]
    reading.assert_on_thread()


def test_a_failed_save_sends_nothing_and_reports(reading, monkeypatch):
    def fail(self):
        raise SaveError(reading.root / "state.json", OSError(28, "No space left"))
    monkeypatch.setattr(State, "save", fail)
    reading.finish("Reading", "41")
    [payload] = reading.wait()
    assert payload["error"] == "SaveError" and payload["pairs"] == []
    assert reading.remote.calls == []


def test_chapters_finished_before_the_job_runs_make_one_write(reading, monkeypatch):
    real = State.flush
    held, entered = threading.Event(), threading.Event()

    def flush(self):
        if threading.current_thread().name == ts.THREAD_NAME and not held.is_set():
            entered.set()
            held.wait(10)
        return real(self)
    monkeypatch.setattr(State, "flush", flush)
    reading.finish("Reading", "41")
    assert entered.wait(5)
    reading.finish("Reading", "42")
    reading.finish("Reading", "43")
    held.set()
    reading.wait(2)
    assert reading.remote.writes() == [("anilist", {"mediaId": 30001, "progress": 43}),
                                       ("mal", {"num_chapters_read": "43"})]
    assert [c[:2] for c in reading.remote.calls].count(("anilist", "entry")) == 1
    reading.assert_on_thread()


def test_nothing_to_send_queues_nothing(folder, monkeypatch):
    f = folder(series("Plain", {}), series("Reading", {"anilist": 30001}))
    f.snap("Reading", "anilist", 30001, 45)
    asked = []
    real = sync.mark_finished

    def record(config, state, title, labels, **kwargs):
        asked.append(title)
        return real(config, state, title, labels, **kwargs)
    monkeypatch.setattr(sync, "mark_finished", record)
    assert f.finish("Plain", "1") is False  # not linked: the engine is not asked
    assert asked == []
    assert f.finish("Reading", "41") is False  # at or below the tracker
    assert f.finish("Reading", "Extra") is False  # no chapter number
    assert asked == ["Reading", "Reading"]
    assert f.svc._thread is None and f.remote.calls == []


def test_auto_sync_off_and_offline_keep_the_mark(reading):
    reading.config.set("trackers.auto_sync", False)
    reading.finish("Reading", "41")
    [payload] = reading.wait()
    assert payload["skipped"] == "auto_sync_off" and reading.remote.calls == []
    assert reading.mark("Reading", "anilist")["state"] == "pending"

    reading.config.set("trackers.auto_sync", True)
    reading.monitor.is_online = False
    reading.finish("Reading", "42")
    [payload] = reading.wait(2)[1:]  # wait() counts every job so far
    assert payload["skipped"] == "offline" and reading.remote.calls == []
    assert reading.mark("Reading", "mal")["attempts"] == 0
    assert reading.svc.request_drain("online") is False  # still offline

    reading.monitor.is_online = True
    assert reading.svc.request_drain("online") is True
    [payload] = reading.wait(3)[2:]
    assert payload["skipped"] is None
    assert reading.remote.writes() == [("anilist", {"mediaId": 30001, "progress": 42}),
                                       ("mal", {"num_chapters_read": "42"})]
    reading.assert_on_thread()


def test_a_drain_asks_for_due_marks_only(folder):
    f = folder(series("Due", {"anilist": 30001}), series("Later", {"anilist": 30002}),
               series("Ahead", {"anilist": 30003}))
    for title, media_id in (("Due", 30001), ("Later", 30002), ("Ahead", 30003)):
        f.snap(title, "anilist", media_id, 40)
        f.remote.add("anilist", media_id, "CURRENT", 40)
        f.state.library.raise_read_elsewhere_upto(title, 41)
    mark = {"since": FETCHED, "state": "pending", "attempts": 0}
    f.state.trackers.set_pending("Due", "anilist", 30001, mark)
    f.state.trackers.set_pending("Later", "anilist", 30002, {
        **mark, "state": "retrying", "attempts": 1,
        "next_attempt_at": "2099-01-01T00:00:00+00:00", "last_error": "unreachable"})
    f.state.save()
    assert f.svc.request_drain("check") is True
    f.wait()
    assert {m for _p, _k, m, _s in f.remote.calls} == {30001}
    calls = f.keyring.calls
    assert f.svc.request_drain("timer") is True
    f.wait(2)
    assert len(f.remote.calls) == 2 and f.keyring.calls == calls  # nothing due
    f.assert_on_thread()


def test_jobs_never_overlap(folder):
    titles = ("A", "B", "C", "D")
    f = folder(*[series(t, {"anilist": 30001 + n}) for n, t in enumerate(titles)])
    for n, title in enumerate(titles):
        f.snap(title, "anilist", 30001 + n, 40)
        f.remote.add("anilist", 30001 + n, "CURRENT", 40)
    f.state.library.raise_read_elsewhere_upto("A", 41)
    f.state.trackers.set_pending("A", "anilist", 30001,
                                 {"since": FETCHED, "state": "pending", "attempts": 0})
    f.state.save()
    f.remote.gate.clear()
    f.svc.request_drain("startup")
    assert f.remote.started.wait(5)
    f.svc.request_drain("timer")
    f.svc.request_drain("online")
    for title in titles[1:]:
        f.finish(title, "41")
    assert sum(1 for job in f.svc._jobs if job[0] == ts.DRAIN_ALL) == 1
    f.remote.gate.set()
    f.wait(5)
    assert f.remote.max_active == 1
    f.assert_on_thread()


def test_shutdown_returns_within_the_grace_with_the_marks_on_disk(reading):
    reading.remote.gate.clear()
    reading.finish("Reading", "41")
    assert reading.remote.started.wait(5)
    start = time.monotonic()
    assert reading.svc.shutdown(grace=0.5) is False
    assert time.monotonic() - start < 1.5
    assert reading.mark("Reading", "anilist")["state"] == "pending"
    # Later completions still mark (the app's last flush saves them) and
    # queue nothing.
    assert reading.finish("Reading", "42") is False
    assert list(reading.svc._jobs) == []
    reading.remote.gate.set()
    reading.svc._thread.join(5)
    assert not reading.svc._thread.is_alive()


def test_a_queued_job_never_starts_after_shutdown(folder):
    f = folder(series("First", {"anilist": 30001}), series("Second", {"anilist": 30002}))
    for title, media_id in (("First", 30001), ("Second", 30002)):
        f.snap(title, "anilist", media_id, 40)
        f.remote.add("anilist", media_id, "CURRENT", 40)
    f.remote.gate.clear()
    f.finish("First", "41")
    assert f.remote.started.wait(5)
    f.finish("Second", "41")
    f.svc.shutdown(grace=0.2)
    f.remote.gate.set()
    f.svc._thread.join(5)
    assert all(media_id != 30002 for _p, _k, media_id, _s in f.remote.calls)
    mark = f.mark("Second", "anilist")
    assert (mark["state"], mark["attempts"]) == ("pending", 0)


def test_events_logs_and_notices_hold_no_secrets(reading, caplog):
    reading.remote.scripted[("anilist", "save")] = [reply({"errors": [{
        "message": "validation", "status": 400,
        "validation": {"progress": [BODY]}}], "data": None}, 400)]
    with caplog.at_level(logging.DEBUG):
        reading.finish("Reading", "41")
        [payload] = reading.wait()
    assert set(payload) == P6_KEYS
    assert all(set(pair) == set(ts._PAIR_KEYS) for pair in payload["pairs"])
    assert all(set(row) == set(ts._SUMMARY_KEYS) for row in payload["summary"].values())
    assert {p["outcome"] for p in payload["pairs"]} == {"failed", "sent"}
    notes, toast = ts.notices(payload, set())
    texts = json.dumps([reading.events, notes, toast]) + caplog.text
    for sentinel in SENTINELS:
        assert sentinel not in texts
    reading.assert_on_thread()


# ── Notifications ───────────────────────────────────────────────────────

def pair(outcome, provider="anilist", title="T", progress=5, at_total=False,
         completed_there=False):
    return {"title": title, "provider": provider, "outcome": outcome,
            "progress": progress, "at_total": at_total, "completed_there": completed_there}


def job(*pairs, reason="finish", summary=None, error=None):
    return {"reason": reason, "title": "T", "skipped": None, "error": error,
            "pairs": list(pairs), "summary": summary or {}, "next_due": None}


@pytest.mark.parametrize("item, kind, words", [
    (pair("held_last_chapter", at_total=True), "warn", ("Completed", "volumes read")),
    (pair("sent", provider="mal", at_total=True), "system", ("last chapter", "yourself")),
    (pair("rereading"), "warn", ("re-read", "Settings → Trackers and press Sync now")),
    (pair("rereading", at_total=True), "warn", ("last chapter", "Finish the re-read")),
    (pair("not_on_list"), "warn", ("no longer on your list",)),
    (pair("failed"), "warn", ("refused",)),
    (pair("out_of_range"), "warn", ("outside the supported range",)),
    (pair("needs_attention"), "warn", ("automatic tries have stopped",)),
    (pair("sent", completed_there=True), "warn", ("Completed by itself", "volumes read")),
])
def test_each_outcome_that_needs_saying_gives_one_notification(item, kind, words):
    notes, _toast = ts.notices(job(item), set())
    [(ntype, text)] = notes
    assert ntype == kind and all(word in text for word in words)


@pytest.mark.parametrize("outcome", ["sent", "added", "up_to_date", "queued", "waiting",
                                     "dropped"])
def test_quiet_outcomes_give_nothing(outcome):
    assert ts.notices(job(pair(outcome)), set()) == ([], None)


def test_a_new_sign_in_is_asked_for_once_per_connection():
    seen = set()
    waiting = {"anilist": {"connected": True, "auth_state": "reauth_required",
                           "pending": 2, "needs_attention": 0}}
    said = [ts.notices(job(reason="timer", summary=waiting), seen)[0] for _ in range(5)]
    assert len(said[0]) == 1 and "2 updates are waiting" in said[0][0][1]
    assert said[1:] == [[]] * 4
    ts.notices(job(summary={"anilist": {"connected": True, "auth_state": "ok"}}), seen)
    assert len(ts.notices(job(summary=waiting), seen)[0]) == 1


def test_many_series_give_one_summary_and_background_jobs_never_toast():
    many = [pair("held_last_chapter", title=f"T{n}") for n in range(4)] + [pair("sent")]
    notes, toast = ts.notices(job(*many), set())
    assert notes == [("warn", "Tracker updates: 1 sent, 0 queued, 4 not sent.")]
    assert toast == "Tracker update not sent (details in Notifications)"
    assert ts.notices(job(*many, reason="check"), set())[1] is None
    assert ts.notices(job(pair("sent", provider="mal", at_total=True)), set())[1] is None


def test_an_internal_error_is_said_once_by_its_class_name():
    seen = set()
    first = ts.notices(job(error="ZeroDivisionError"), seen)[0]
    assert first == [("error", "Tracker updates could not be sent (internal error: "
                               "ZeroDivisionError).")]
    assert ts.notices(job(error="ZeroDivisionError"), seen)[0] == []


def test_an_anilist_last_chapter_from_the_reader_is_held(folder):
    f = folder(series("Last", {"anilist": 30001, "mal": 40001}))
    f.remote.add("anilist", 30001, "CURRENT", 16, total=17)
    f.remote.add("mal", 40001, "reading", 16, total=17)
    f.finish("Last", "17")
    [payload] = f.wait()
    assert f.remote.writes() == [("mal", {"num_chapters_read": "17"})]
    assert [c[:2] for c in f.remote.calls if c[0] == "anilist"] == [("anilist", "entry")]
    notes, toast = ts.notices(payload, set())
    assert any("Completed" in text and "volumes read" in text for _t, text in notes)
    assert toast is not None
    f.assert_on_thread()


# ── Retry timer ─────────────────────────────────────────────────────────

def test_the_next_due_time_and_the_timer_delay(folder):
    f = folder(series("A", {"anilist": 30001}), series("B", {"anilist": 30002}))
    now = datetime.now(timezone.utc).timestamp()
    assert ts.next_due(f.config, f.state) is None  # no mark
    f.state.trackers.set_pending("B", "anilist", 30002,
                                 {"since": FETCHED, "state": "pending", "attempts": 0})
    assert ts.next_due(f.config, f.state) is None  # waiting, no time
    due = datetime.fromtimestamp(now + 60, timezone.utc).isoformat(timespec="seconds")
    f.state.trackers.set_pending("A", "anilist", 30001, {
        "since": FETCHED, "state": "retrying", "attempts": 1,
        "next_attempt_at": due, "last_error": "unreachable"})
    assert ts.next_due(f.config, f.state) == pytest.approx(now + 60, abs=1)
    assert ts.timer_delay({"next_due": now + 60}, now) == pytest.approx(62)
    assert ts.timer_delay({"next_due": now + 1}, now) == ts.TIMER_MIN
    assert ts.timer_delay({"next_due": now + 86400}, now) == ts.TIMER_MAX
    waiting = {"summary": {"anilist": {"connected": True, "pending": 1}}, "next_due": None}
    assert ts.timer_delay(waiting, now) == ts.TIMER_MAX
    assert ts.timer_delay({"summary": {}, "next_due": None}, now) is None


# ── Robustness and the call shape ───────────────────────────────────────

def test_an_unexpected_error_is_reported_by_name_and_the_thread_goes_on(reading,
                                                                        monkeypatch):
    real = sync.drain
    calls = []

    def flaky(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise ZeroDivisionError("sentinel-detail")
        return real(*args, **kwargs)
    monkeypatch.setattr(sync, "drain", flaky)
    reading.finish("Reading", "41")
    [first] = reading.wait()
    assert first["error"] == "ZeroDivisionError"
    assert "sentinel-detail" not in json.dumps(reading.events)
    assert reading.svc.request_drain("timer") is True
    [second] = reading.wait(2)[1:]
    assert second["error"] is None
    assert len(reading.remote.writes()) == 2


def test_the_drain_is_automatic_and_carries_no_consent(reading, monkeypatch):
    real = sync.drain
    seen = []

    def spy(config, state, mode, **kwargs):
        seen.append((mode, kwargs))
        return real(config, state, mode, **kwargs)
    monkeypatch.setattr(sync, "drain", spy)
    reading.finish("Reading", "41")
    reading.wait()
    reading.svc.request_drain("check")
    reading.wait(2)
    (finish_mode, finish_kwargs), (check_mode, check_kwargs) = seen
    assert finish_mode == check_mode == sync.AUTO
    assert finish_kwargs["limits"] == sync.READ_LIMITS
    assert finish_kwargs["pairs"] == [("Reading", "anilist"), ("Reading", "mal")]
    assert check_kwargs["limits"] == sync.CHECK_LIMITS and "pairs" not in check_kwargs
    for kwargs in (finish_kwargs, check_kwargs):
        assert not {"resume", "reread", "complete"} & set(kwargs)
        assert callable(kwargs["stop"])


# ── The app's handler for a finished job ────────────────────────────────

class _Timer:
    def __init__(self):
        self.started = []
        self.stopped = 0

    def start(self, msec):
        self.started.append(msec)

    def stop(self):
        self.stopped += 1


def test_the_app_shows_what_needs_the_user_and_arms_the_retry_timer(qapp, theme,
                                                                    tmp_path):
    """The real handler of the window, on a stand-in that has only what it
    uses: notifications, at most one toast, the single-shot timer."""
    from PySide6.QtWidgets import QWidget

    from memanga.gui.app import MeMangaApp
    from memanga.gui.components.toast import Toast

    page = QWidget()
    bus = EventBus()
    state = State(config_dir=tmp_path)
    app = SimpleNamespace(app_state=state, events=bus, _tracker_seen=set(),
                          _tracker_timer=_Timer(),
                          _stack=SimpleNamespace(currentWidget=lambda: page))
    handle = MeMangaApp._on_tracker_sync_finished
    waiting = {"anilist": {"connected": True, "auth_state": "reauth_required",
                           "pending": 1, "needs_attention": 0}}
    held = {"title": "T", "provider": "anilist", "outcome": "held_last_chapter",
            "progress": 17, "at_total": True, "completed_there": False}

    handle(app, {"reason": "finish", "title": "T", "skipped": None, "error": None,
                 "pairs": [held], "summary": waiting, "next_due": None})
    texts = [n["message"] for n in state.get_notifications()]
    assert len(texts) == 2
    assert any("Completed" in t and "volumes read" in t for t in texts)
    assert any("needs a new sign-in" in t for t in texts)
    assert bus._queue.get_nowait() == ("notification_added", {})
    assert len(page.findChildren(Toast)) == 1
    assert app._tracker_timer.started == [int(ts.TIMER_MAX * 1000)]

    # A background drain later: the sign-in is not asked again, no toast,
    # the timer follows the next due time.
    due = datetime.now(timezone.utc).timestamp() + 60
    handle(app, {"reason": "timer", "title": None, "skipped": None, "error": None,
                 "pairs": [held], "summary": waiting, "next_due": due})
    texts = [n["message"] for n in state.get_notifications()]
    assert sum("needs a new sign-in" in t for t in texts) == 1
    assert len(page.findChildren(Toast)) == 1
    assert app._tracker_timer.started[-1] == pytest.approx(62_000, abs=2_000)

    # Nothing waiting: no timer.
    handle(app, {"reason": "timer", "title": None, "skipped": None, "error": None,
                 "pairs": [], "summary": {}, "next_due": None})
    assert app._tracker_timer.stopped == 1
    page.deleteLater()
