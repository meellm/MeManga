"""Sync now through the app's tracker service, without a window.

The test thread plays the Qt thread: it calls the service and takes the
results by request number. The providers are the engine tests' fake at
the requests boundary, guarded so that every request must come from the
tracker thread; tokens live in an in-memory keyring with the same guard.
Clocks and sleeps are fakes. Ids, titles, names and tokens are invented.
"""

from __future__ import annotations

import json
import logging
import threading
import time

import pytest
import requests

from memanga.config import Config
from memanga.gui import tracker_service as ts
from memanga.gui import tracker_texts as tt
from memanga.gui.events import EventBus
from memanga.gui.tracker_service import TrackerService
from memanga.state import State
from memanga.trackers import sync
from memanga.trackers.http import RateLimiter, Transport
from memanga.trackers.model import ANILIST, MAL, PROVIDERS, RemoteEntry, snapshot_record
from memanga.trackers.tokens import Tokens, TokenStore

from test_trackers_sync import (
    ACCOUNT_IDS,
    ACCOUNT_NAME,
    ANILIST_TOKEN,
    CIDS,
    FETCHED,
    MAL_CLIENT,
    MAL_TOKENS,
    Clock,
    FakeTrackers,
    MemoryKeyring,
    body,
    reply,
    series,
    update_body,
)

from .test_tracker_accounts import wait_for_job_end
from .test_tracker_service import _guards  # noqa: F401  (autouse fixture)

S4_PREVIEW = {"read", "failed", "fetched_at", "pull", "push", "held", "notes"}
S4_ROW = {"key", "kind", "title", "provider", "local", "remote", "send", "status_from",
          "status_to", "tag", "at_total", "needs_pull", "needs_push", "last_chapter",
          "seconds"}
S4_DONE = {"raised", "stopped", "summary", "pairs"}
S4_PAIR = {"title", "provider", "outcome", "progress", "at_total", "completed_there",
           "confirmed_last", "reading", "changed"}
BODY = "sentinel-provider-body"


def _on_tracker_thread(violations):
    thread = threading.current_thread()
    if thread.name != ts.THREAD_NAME or thread is threading.main_thread():
        violations.append(thread.name)


class GuardedTrackers(FakeTrackers):
    """The engine tests' providers; every request must come from the
    tracker thread. ``gate`` holds requests while clear; ``started`` is
    set when one arrives."""

    def __init__(self):
        super().__init__()
        self.violations = []
        self.gate = threading.Event()
        self.gate.set()
        self.started = threading.Event()
        self._count = threading.Lock()
        self.active = 0
        self.max_active = 0

    def request(self, method, url, **kwargs):
        _on_tracker_thread(self.violations)
        with self._count:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            self.started.set()
            assert self.gate.wait(10), "the test never let the request through"
            return super().request(method, url, **kwargs)
        finally:
            with self._count:
                self.active -= 1


class GuardedKeyring(MemoryKeyring):
    """Every call must come from the tracker thread once ``strict``;
    ``gate`` holds a call while clear."""

    def __init__(self):
        super().__init__()
        self.strict = False
        self.violations = []
        self.gate = threading.Event()
        self.gate.set()
        self.started = threading.Event()

    def _check(self):
        if self.strict:
            _on_tracker_thread(self.violations)
            self.started.set()
            assert self.gate.wait(10)

    def get_password(self, service, key):
        self._check()
        return super().get_password(service, key)

    def set_password(self, service, key, value):
        self._check()
        super().set_password(service, key, value)

    def delete_password(self, service, key):
        self._check()
        self.values.pop((service, key), None)


class Home:
    """A library with both trackers connected, and the service on fakes."""

    def __init__(self, root, manga):
        self.root = root
        self.config = Config(config_dir=root)
        self.config.set("manga", [dict(m) for m in manga])
        self.config.set("trackers.mal.client_id", MAL_CLIENT)
        self.config.save()
        self.state = State(config_dir=root)
        self.keyring = GuardedKeyring()
        self.store = TokenStore(root, keyring=self.keyring)
        for provider in PROVIDERS:
            self.state.trackers.connect_account(
                provider, ACCOUNT_IDS[provider], ACCOUNT_NAME,
                connection_id=CIDS[provider], auth_state="ok")
        self.store.save(ANILIST, CIDS[ANILIST], Tokens(ANILIST_TOKEN))
        self.store.save(MAL, CIDS[MAL], MAL_TOKENS)
        self.keyring.strict = True
        self.fake = GuardedTrackers()
        self.clock = Clock()
        self.transports = {
            p: Transport(p, session=self.fake,
                         limiter=RateLimiter(clock=self.clock, wall=self.clock),
                         clock=self.clock, sleep=self.clock.sleep)
            for p in PROVIDERS}
        self.bus = EventBus()
        self.events = []
        self.svc = TrackerService(self.bus, lambda: self.config, lambda: self.state,
                                  token_store=self.store, transports=self.transports,
                                  clock=self.clock, monotonic=self.clock,
                                  sleep=self.clock.sleep)

    def upto(self, title, value):
        self.state.library.raise_read_elsewhere_upto(title, value)
        self.state.save()

    def media(self, title, provider):
        entry = next(m for m in self.config.get("manga") if m["title"] == title)
        return entry["trackers"][provider]["id"]

    def mark(self, title, provider):
        self.state.trackers.set_pending(title, provider, self.media(title, provider),
                                        {"since": "2026-11-28T10:00:00+00:00",
                                         "state": "pending", "attempts": 0})
        self.state.save()

    def pending(self, title, provider):
        return State(config_dir=self.root).trackers.get_pending(
            title, provider, self.media(title, provider))

    def pump(self):
        while not self.bus._queue.empty():
            self.events.append(self.bus._queue.get_nowait())
        return self.events

    def until(self, rid, *steps, timeout=10):
        found = []
        deadline = time.monotonic() + timeout
        last = (ts.STEP_FAILED, ts.STEP_OUTDATED, ts.STEP_DONE)
        while True:
            self.pump()
            found += self.svc.take(rid)
            if any(r.step in steps or r.step in last for r in found):
                wait_for_job_end(self.svc, found)
                self.pump()
                return found
            assert time.monotonic() < deadline, f"no {steps} for request {rid}"
            time.sleep(0.02)

    def read(self):
        rid = self.svc.sync_preview()
        [result] = self.until(rid, ts.STEP_PREVIEW)
        assert result.step == ts.STEP_PREVIEW
        return rid, result.data

    def idle(self, timeout=10):
        deadline = time.monotonic() + timeout
        while self.svc.busy:
            assert time.monotonic() < deadline, "the tracker thread stayed busy"
            time.sleep(0.02)
        self.pump()

    def finished(self):
        return [d for t, d in self.pump() if t == ts.EVENT_FINISHED]

    def files(self):
        return {name: (self.root / name).read_bytes()
                for name in ("config.yaml", "state.json")}

    def assert_threads(self):
        assert self.fake.violations == [] and self.keyring.violations == []


@pytest.fixture
def home(tmp_path):
    made = []

    def make(*manga):
        root = tmp_path / f"home{len(made)}"
        root.mkdir()
        h = Home(root, manga)
        made.append(h)
        return h
    yield make
    for h in made:
        h.fake.gate.set()
        h.keyring.gate.set()
        h.svc.shutdown(2.0)


@pytest.fixture
def pulled(home):
    """A raise from AniList and the MyAnimeList push it leads to."""
    h = home(series("Pulled", {ANILIST: 30001, MAL: 40001}))
    h.upto("Pulled", 12)
    h.fake.add(ANILIST, 30001, "CURRENT", 50)
    h.fake.add(MAL, 40001, "reading", 40)
    return h


@pytest.fixture
def held_rows(home):
    """A series to add again on MyAnimeList, a re-read one, and one
    ordinary push."""
    h = home(series("Removed", {MAL: 40005}), series("Again", {MAL: 40007}),
             series("Ahead", {ANILIST: 30002}))
    for title, value in (("Removed", 6), ("Again", 10), ("Ahead", 9)):
        h.upto(title, value)
    entry = RemoteEntry(MAL, 40005, "reading", 5, None, False, None, None)
    h.state.trackers.set_snapshot("Removed", MAL, snapshot_record(entry, FETCHED))
    h.state.save()
    h.fake.add(MAL, 40007, "completed", 2, rereading=True)
    h.fake.add(ANILIST, 30002, "CURRENT", 5)
    return h


def two_ahead(home, provider=ANILIST):
    h = home(series("First", {provider: 30001}), series("Second", {provider: 30002}))
    for title, media_id in (("First", 30001), ("Second", 30002)):
        h.upto(title, 9)
        h.fake.add(provider, media_id, "CURRENT", 1)
    return h


def test_the_read_runs_on_the_tracker_thread_and_stores_only_what_it_read(pulled):
    before = pulled.files()
    rid, data = pulled.read()
    assert set(data) == S4_PREVIEW
    assert all(set(row) == S4_ROW for row in data["pull"] + data["push"] + data["held"])
    assert data["read"] == [ANILIST, MAL] and data["failed"] == []
    [push] = data["push"]
    assert (push["key"], push["needs_pull"], push["needs_push"]) == (
        ["push", "Pulled", MAL], True, False)
    assert [d for t, d in pulled.events if t == ts.EVENT_REQUEST] == [{"request": rid}]
    assert {t for t, _d in pulled.events} == {ts.EVENT_REQUEST, "library_updated"}
    stored = State(config_dir=pulled.root)
    assert [stored.trackers.get_snapshot("Pulled", p)["remote_progress"] for p in PROVIDERS] == [50, 40]
    assert stored.library.get_progress("Pulled") == 12
    assert pulled.files()["config.yaml"] == before["config.yaml"]
    assert pulled.fake.writes() == []
    pulled.assert_threads()


def test_a_read_ends_a_running_drain_between_series(home):
    h = two_ahead(home)
    for title in ("First", "Second"):
        h.mark(title, ANILIST)
    h.fake.gate.clear()
    assert h.svc.request_drain("timer")
    assert h.fake.started.wait(5)
    rid = h.svc.sync_preview()
    h.fake.gate.set()
    h.until(rid, ts.STEP_PREVIEW)
    [drained] = h.finished()
    outcomes = {p["title"]: p["outcome"] for p in drained["pairs"]}
    assert outcomes == {"First": "sent", "Second": "waiting"}
    mark = h.pending("Second", ANILIST)
    assert (mark["state"], mark["attempts"]) == ("pending", 0)
    assert h.fake.max_active == 1
    h.assert_threads()


@pytest.mark.parametrize("end", ["cancel", "done"])
def test_no_automatic_job_runs_while_a_sync_request_is_open(home, end):
    h = home(series("First", {ANILIST: 30001}), series("Level", {ANILIST: 30003}))
    h.upto("First", 9)
    h.upto("Level", 5)
    h.fake.add(ANILIST, 30001, "CURRENT", 1)
    h.fake.add(ANILIST, 30003, "CURRENT", 5)
    rid, data = h.read()
    assert [r["title"] for r in data["push"]] == ["First"]  # "Level" has no row
    calls = len(h.fake.calls)
    # A completion of a series without a row: the plan stays current.
    h.state.mark_chapter_read("Level", "6")
    assert h.svc.chapter_finished("Level", ["6"]) is True
    assert h.svc.request_drain("timer") is True
    status = h.svc.request_status()
    [answer] = h.until(status, ts.STEP_STATUS)  # a status job still runs
    assert answer.step == ts.STEP_STATUS
    time.sleep(0.3)
    assert len(h.fake.calls) == calls
    assert {job[0] for job in h.svc._jobs} == {ts.FINISH, ts.DRAIN_ALL}
    if end == "cancel":
        assert h.svc.cancel(rid) is True
    else:
        assert h.svc.sync_apply(rid, True, True, []) is True
        assert h.until(rid, ts.STEP_DONE)[-1].step == ts.STEP_DONE
    h.idle()
    assert h.svc._jobs == type(h.svc._jobs)()
    assert len(h.fake.calls) > calls  # the held-back jobs ran afterwards
    h.assert_threads()


def test_apply_passes_exactly_the_ticked_held_rows_and_requires_a_current_plan(
        held_rows, monkeypatch):
    h = held_rows
    seen = []
    real = sync.apply

    def spy(*args, **kwargs):
        seen.append(kwargs)
        return real(*args, **kwargs)
    monkeypatch.setattr(sync, "apply", spy)
    rid, data = h.read()
    keys = {row["kind"]: row["key"] for row in data["held"]}
    assert set(keys) == {"add_again", "reread"}
    assert h.svc.sync_apply(rid, True, True, [["reread", "Nope", MAL]]) is False
    assert h.svc.sync_apply(rid, True, True, [keys["add_again"]]) is True
    assert h.svc.sync_apply(rid, True, True, [keys["add_again"]]) is False  # once
    h.until(rid, ts.STEP_DONE)
    [kwargs] = seen
    assert kwargs["require_current"] is True
    assert [r.key for r in kwargs["held"]] == [tuple(keys["add_again"])]
    assert h.fake.entries[(MAL, 40005)]["progress"] == 6       # added again
    assert h.fake.entries[(MAL, 40007)]["progress"] == 2       # re-read: untouched
    assert h.pending("Again", MAL) is None
    rid, _data = h.read()
    assert h.svc.sync_apply(rid, True, True, [["reread", "Nope", MAL]]) is False
    assert len(seen) == 1  # an unknown key runs nothing
    h.assert_threads()


@pytest.fixture
def last(home):
    h = home(series("Last", {ANILIST: 30001, MAL: 40001}))
    h.upto("Last", 17)
    h.fake.add(ANILIST, 30001, "CURRENT", 16, total=17)
    h.fake.add(MAL, 40001, "reading", 16, total=17)
    return h


@pytest.mark.parametrize("case", ["ticked", "total-changed", "unticked"])
def test_an_anilist_last_chapter_is_sent_only_when_ticked_and_unchanged(last, case):
    rid, data = last.read()
    [row] = data["held"]
    assert (row["kind"], row["provider"], row["last_chapter"]) == (
        "last_chapter", ANILIST, True)
    [mal_row] = data["push"]
    assert (mal_row["provider"], mal_row["at_total"]) == (MAL, True)
    if case == "total-changed":
        last.fake.entries[(ANILIST, 30001)].update(progress=15, total=16)
    held = [] if case == "unticked" else [row["key"]]
    assert last.svc.sync_apply(rid, True, True, held) is True
    [done] = [r for r in last.until(rid, ts.STEP_DONE) if r.step == ts.STEP_DONE]
    al_writes = last.fake.writes(ANILIST)
    pair = {p["provider"]: p for p in done.data["pairs"]}
    if case == "ticked":
        assert [body(w) for w in al_writes] == [{"mediaId": 30001, "progress": 17}]
        assert pair[ANILIST]["confirmed_last"] is True
    elif case == "total-changed":
        assert al_writes == []
        assert pair[ANILIST]["outcome"] == "held_last_chapter"
        assert pair[ANILIST]["changed"] is True
    else:
        assert al_writes == []
    assert [body(w) for w in last.fake.writes(MAL)] == [update_body(MAL, 40001, 17)]
    last.assert_threads()


@pytest.mark.parametrize("pull, told", [(True, [{"action": "tracker_sync"}]), (False, [])])
def test_the_pages_are_told_only_when_something_was_raised(pulled, pull, told):
    rid, _data = pulled.read()
    pulled.events.clear()
    assert pulled.svc.sync_apply(rid, pull, True, []) is True
    assert pulled.until(rid, ts.STEP_DONE)[-1].step == ts.STEP_DONE
    assert [d for t, d in pulled.pump() if t == "library_updated"] == told
    assert pulled.state.library.get_read_elsewhere_upto("Pulled") == (50 if pull else 12)
    assert pulled.fake.writes(ANILIST) == []
    assert [body(w) for w in pulled.fake.writes(MAL)] == (
        [update_body(MAL, 40001, 50)] if pull else [])
    pulled.assert_threads()


@pytest.mark.parametrize("change", ["expired", "connection", "library", "progress"])
def test_a_plan_outdated_at_apply_changes_nothing(pulled, change):
    rid, _data = pulled.read()
    if change == "expired":
        pulled.clock.now += 901
    elif change == "connection":
        pulled.state.trackers.disconnect(MAL)
    elif change == "library":
        pulled.config.set("manga", [series("Pulled", {ANILIST: 30001})])
        pulled.config.save()
    else:
        pulled.upto("Pulled", 13)
    before, calls = pulled.files(), len(pulled.fake.calls)
    assert pulled.svc.sync_apply(rid, True, True, []) is True
    [result] = pulled.until(rid)
    assert (result.step, result.code) == (ts.STEP_OUTDATED, change)
    pulled.idle()
    assert pulled.files() == before and len(pulled.fake.calls) == calls
    assert all(t != ts.EVENT_STARTED for t, _d in pulled.events)
    rid, data = pulled.read()  # a new read works
    assert data["read"]
    pulled.assert_threads()


def test_each_cancel_before_the_apply_started_sends_nothing(pulled):
    # Queued behind a running status job.
    pulled.keyring.gate.clear()
    pulled.keyring.started.clear()
    pulled.svc.request_status()
    assert pulled.keyring.started.wait(5)
    rid = pulled.svc.sync_preview()
    assert pulled.svc.cancel(rid) is True
    pulled.keyring.gate.set()
    pulled.idle()
    assert pulled.fake.calls == [] and pulled.svc.take(rid) == []

    # While the read runs: the next tracker is not read, the plan is dropped.
    before = pulled.files()
    pulled.fake.gate.clear()
    pulled.fake.started.clear()
    rid = pulled.svc.sync_preview()
    assert pulled.fake.started.wait(5)
    assert pulled.svc.cancel(rid) is True
    pulled.fake.gate.set()
    pulled.idle()
    assert pulled.svc.take(rid) == [] and pulled.files() == before
    assert all(c.provider == ANILIST for c in pulled.fake.calls)

    # In review.
    rid, _data = pulled.read()
    before = pulled.files()
    assert pulled.svc.cancel(rid) is True
    assert pulled.svc.sync_apply(rid, True, True, []) is False
    pulled.idle()
    assert pulled.files() == before

    # Apply asked, not started (the thread is busy with a status job).
    rid, _data = pulled.read()
    before = pulled.files()
    pulled.keyring.gate.clear()
    pulled.keyring.started.clear()
    pulled.svc.request_status()
    assert pulled.keyring.started.wait(5)
    assert pulled.svc.sync_apply(rid, True, True, []) is True
    assert pulled.svc.cancel(rid) is True
    pulled.keyring.gate.set()
    pulled.idle()
    assert pulled.fake.writes() == [] and pulled.files() == before
    pulled.assert_threads()


def test_a_cancel_during_the_apply_stops_between_series_and_is_told(home):
    h = two_ahead(home)
    rid, _data = h.read()
    h.fake.gate.clear()
    h.fake.started.clear()
    assert h.svc.sync_apply(rid, False, True, []) is True
    assert h.fake.started.wait(5)
    assert h.svc.cancel(rid) is False  # started: it stops, it is not undone
    h.fake.gate.set()
    h.idle()
    assert h.svc.take(rid) == []
    [finished] = [d for d in h.finished() if d["reason"] == "sync"]
    assert (finished["request"], finished["stopped"]) == (rid, True)
    outcomes = {p["title"]: p["outcome"] for p in finished["pairs"]}
    assert outcomes == {"First": "sent", "Second": "waiting"}
    mark = h.pending("Second", ANILIST)
    assert (mark["state"], mark["attempts"]) == ("pending", 0)
    h.assert_threads()


def test_stop_ends_the_apply_between_two_series(home):
    h = two_ahead(home)
    rid, _data = h.read()
    h.fake.hook = (lambda provider, kind: h.svc.sync_stop(rid)
                   if kind == "save" else None)
    assert h.svc.sync_apply(rid, False, True, []) is True
    [done] = [r for r in h.until(rid, ts.STEP_DONE) if r.step == ts.STEP_DONE]
    assert set(done.data) == S4_DONE
    assert all(set(p) == S4_PAIR for p in done.data["pairs"])
    assert done.data["stopped"] is True
    outcomes = {p["title"]: p["outcome"] for p in done.data["pairs"]}
    assert outcomes == {"First": "sent", "Second": "waiting"}
    assert [body(w) for w in h.fake.writes()] == [update_body(ANILIST, 30001, 9)]
    h.assert_threads()


def test_one_tracker_action_at_a_time(pulled):
    svc = pulled.svc
    # A sync while a MyAnimeList sign-in waits for its pasted address.
    sign_in = svc.begin_mal(listen=False)
    pulled.until(sign_in, ts.STEP_STARTED)
    [refused] = pulled.until(svc.sync_preview())
    assert refused.code == ts.BUSY
    svc.cancel(sign_in)
    pulled.idle()
    signin = svc._signin_thread
    signin.join(5)

    # A sync while a connect checks with the provider.
    pulled.fake.gate.clear()
    pulled.fake.started.clear()
    connect = svc.connect_anilist(ANILIST_TOKEN)
    assert pulled.fake.started.wait(5)
    [refused] = pulled.until(svc.sync_preview())
    assert refused.code == ts.BUSY
    svc.cancel(connect)
    pulled.fake.gate.set()
    pulled.idle()

    # A sync while a disconnect runs.
    pulled.keyring.gate.clear()
    pulled.keyring.started.clear()
    gone = svc.disconnect(MAL)
    assert pulled.keyring.started.wait(5)
    [refused] = pulled.until(svc.sync_preview())
    assert refused.code == ts.BUSY
    pulled.keyring.gate.set()
    pulled.until(gone, ts.STEP_DISCONNECTED)
    pulled.idle()

    # During a sync: a second sync, a sign-in, a connect, a disconnect.
    rid, _data = pulled.read()
    for other in (svc.sync_preview(), svc.begin_mal(listen=False),
                  svc.connect_anilist(ANILIST_TOKEN), svc.disconnect(ANILIST)):
        [refused] = pulled.until(other)
        assert refused.code == ts.BUSY
    svc.cancel(rid)

    # A sync while an import waits (paused).
    assert svc.pause() is True
    [refused] = pulled.until(svc.sync_preview())
    assert refused.code == ts.BUSY
    svc.resume()
    pulled.assert_threads()


def test_shutdown_during_an_apply_returns_within_the_grace(pulled):
    rid, _data = pulled.read()
    pulled.fake.gate.clear()
    pulled.fake.started.clear()
    assert pulled.svc.sync_apply(rid, True, True, []) is True
    assert pulled.fake.started.wait(5)
    start = time.monotonic()
    assert pulled.svc.shutdown(0.5) is False  # a request is on the wire
    assert time.monotonic() - start < 1.5
    on_disk = State(config_dir=pulled.root)
    assert on_disk.library.get_read_elsewhere_upto("Pulled") == 50
    assert on_disk.trackers.get_pending("Pulled", MAL, 40001)["state"] == "pending"
    pulled.fake.gate.set()
    pulled.svc._thread.join(5)
    assert pulled.svc.take(rid) == []


def test_a_sync_job_gives_no_series_notice_and_a_closed_one_gives_one():
    waiting = {"anilist": {"connected": True, "auth_state": "reauth_required",
                           "pending": 1, "needs_attention": 0}}
    held = {"title": "T", "provider": "anilist", "outcome": "held_last_chapter",
            "progress": 17, "at_total": True, "completed_there": False}
    job = {"reason": "sync", "title": None, "skipped": None, "error": None,
           "pairs": [held], "summary": waiting, "next_due": None,
           "request": 3, "raised": 1, "stopped": True}
    seen = set()
    notes, toast = ts.notices(job, seen)
    assert toast is None
    [(_kind, text)] = notes
    assert "needs a new sign-in" in text
    assert ts.notices(job, seen) == ([], None)

    pairs = [{"outcome": "sent"}, {"outcome": "waiting"}, {"outcome": "failed"},
             {"outcome": "up_to_date"}]
    assert ts.sync_closed_notice({**job, "pairs": pairs}) == (
        "warn", "Tracker sync stopped: 1 raised here, 1 sent, 1 not sent, 1 still "
        "queued.", "Tracker sync stopped (details in Notifications)")
    assert ts.sync_closed_notice({**job, "pairs": pairs, "stopped": False})[2] == \
        "Tracker sync finished (details in Notifications)"
    assert ts.sync_closed_notice({**job, "skipped": "outdated"})[1] == \
        tt.SYNC_CLOSED_OUTDATED

    automatic = {**job, "reason": "finish"}
    [(_kind, text)] = ts.notices(automatic, {"signin:anilist"})[0]
    assert "open Settings → Trackers and press Sync now" in text
    assert "memanga tracker" not in text


def test_every_sync_sentence(monkeypatch):
    monkeypatch.setattr(tt, "local_time", lambda value: "HH:MM")
    al_last = {"kind": "last_chapter", "title": "T", "provider": "anilist", "send": 17,
               "remote": 16, "last_chapter": True}
    al_new = {**al_last, "remote": None}
    again = {"kind": "add_again", "title": "T", "provider": "mal", "send": 6,
             "remote": None, "last_chapter": False}
    again_total = {**again, "provider": "anilist", "send": 17, "last_chapter": True}
    resume = {"kind": "resume", "title": "T", "provider": "anilist", "send": 4}
    reread = {"kind": "reread", "title": "T", "provider": "mal", "send": 10, "remote": 2}
    statements = {
        "al_last": (al_last, "T: chapter 17 is the last chapter on AniList. If it is "
                    "sent, AniList marks the series Completed and sets your volumes "
                    "read there to the full count, replacing the number you have.",
                    "Send chapter 17 to AniList", "Send chapter 17 of T to AniList"),
        "al_new": (al_new, "T is not on your AniList list, and chapter 17 is its last "
                   "chapter. If it is added, AniList may mark it Completed and set the "
                   "volumes read to the full count.", "Add it to AniList at chapter 17",
                   "Add T to AniList at chapter 17"),
        "again": (again, "T is no longer on your MyAnimeList list.",
                  "Add it again to MyAnimeList at chapter 6",
                  "Add T again to MyAnimeList at chapter 6"),
        "again_total": (again_total, "T is no longer on your AniList list. Chapter 17 "
                        "is its last chapter: AniList may mark it Completed and set the "
                        "volumes read to the full count.",
                        "Add it again to AniList at chapter 17",
                        "Add T again to AniList at chapter 17"),
        "resume": (resume, "T is dropped on AniList and Reading here. This goes with "
                   "its update above.", "Mark it as Reading on AniList",
                   "Mark T as Reading on AniList"),
        "reread": (reread, "T is being re-read on MyAnimeList (chapter 2 there).",
                   "Send chapter 10 to MyAnimeList",
                   "Send chapter 10 of T to MyAnimeList"),
    }
    for row, statement, box, name in statements.values():
        assert tt.held_statement(row) == statement
        assert tt.held_box_text(row) == box
        assert tt.held_box_name(row) == name
    for key in ("al_last", "al_new", "again_total"):
        text = statements[key][1]
        assert "Completed" in text and "volumes read" in text
    mal_push = {"title": "T", "provider": "mal", "remote": 16, "send": 17,
                "at_total": True, "last_chapter": False, "tag": "ahead"}
    assert tt.push_line(mal_push) == (
        "T: MyAnimeList 16 → 17 (ahead) (last chapter; the status is left to you)")
    assert tt.push_line({"title": "T", "provider": "anilist", "remote": 3, "send": 5,
                         "status_from": "PAUSED", "status_to": "CURRENT",
                         "tag": "after_pull"}, applied=False) == (
        "T: AniList 3 → 5, Paused → Reading (after the raise) (not applied: needs the "
        "raise above)")
    assert tt.pull_line({"title": "T", "provider": "anilist", "local": 5, "send": 7}) \
        == "T: here 5 → 7 (from AniList)"
    assert tt.sync_summary(2, 3, 1, 4, has_raise=True, has_send=True) == \
        "Raise 2 here · send 3 · 1 of 4 held updates."
    assert tt.sync_summary(0, 0, 0, 2, has_raise=True, has_send=True) == \
        "Nothing is selected."
    assert tt.duration_text(61) == "About 2 minutes at the trackers' limits."
    assert tt.duration_text(60) is None
    assert tt.sync_reading_text(["anilist", "mal"]) == "Reading AniList and MyAnimeList…"
    outdated = {code: tt.outdated_text(code)
                for code in ("expired", "connection", "library", "progress")}
    assert outdated["expired"] == ("This read is more than 15 minutes old. Nothing was "
                                   "changed. Read the trackers again.")
    assert outdated["library"] == ("The library changed since the read. Nothing was "
                                   "changed. Read the trackers again.")
    assert tt.sync_failure_text("internal", {"error": "KeyError", "phase": "apply"}) \
        == ("The sync did not finish (KeyError). Part of it may have been applied. "
            "Read the trackers again to see what is left.")
    assert tt.sync_failure_text("busy", {}) == "Another tracker action is in progress."
    notes = [tt.note_line({"code": code, "provider": "anilist", "title": "T"},
                          backoff_until=time.time() + 60)
             for code in ("not_connected", "sign_in", "backoff", "settings",
                          "read_failed", "stopped", "unconfirmed", "needs_attention",
                          "not_returned", "out_of_range", "reread_at_total", None)]
    assert notes[1] == "AniList needs a new sign-in. Reconnect it in Settings → Trackers."
    assert notes[2] == "AniList asked MeManga to wait until HH:MM."
    assert notes[-1] == "AniList could not be read. Try again later."
    assert tt.note_line({"code": "store_unread", "provider": "mal"}) == (
        "The saved MyAnimeList sign-in could not be read. Unlock the system keyring, "
        "then try again.")
    pairs = [
        {"provider": "mal", "title": "T", "outcome": "sent", "progress": 17,
         "at_total": True},
        {"provider": "anilist", "title": "T", "outcome": "sent", "progress": 17,
         "at_total": True, "confirmed_last": True, "completed_there": True},
        {"provider": "anilist", "title": "T", "outcome": "held_last_chapter",
         "progress": 17},
        {"provider": "anilist", "title": "T", "outcome": "held_last_chapter",
         "progress": 16, "changed": True},
        {"provider": "anilist", "title": "T", "outcome": "sent", "progress": 5,
         "reading": True},
        {"provider": "anilist", "title": "T", "outcome": "waiting", "progress": 5},
        {"provider": "anilist", "title": "T", "outcome": "queued", "progress": 5},
    ]
    lines = [tt.result_line(p, {}, time.time()) for p in pairs]
    assert lines[0] == (
        "MyAnimeList: T chapter 17 sent. That is the last chapter there. MeManga does "
        "not mark it Completed on MyAnimeList, because MyAnimeList then also changes "
        "the volumes read; set it there yourself when you want.")
    assert lines[1] == ("AniList: T chapter 17 sent. AniList marked it Completed and "
                        "sets the volumes read with that, as shown before you "
                        "confirmed.")
    assert "Read the trackers again and tick it to send it." in lines[2]
    assert lines[3] == ("AniList: T not sent: the last chapter changed since the read. "
                        "Read the trackers again.")
    assert lines[4].endswith("Now Reading there.")
    assert lines[5] == "AniList: T: not sent yet; it stays queued."
    assert lines[6] == "AniList: T: not sent: it could not be reached; it stays queued."
    assert tt.not_ticked_line(2) == "2 held updates were not ticked and were not sent."
    everything = json.dumps([statements, notes, lines, outdated, tt.STOPPED_TEXT,
                             tt.sync_closed_text(stopped=True, raised=1, sent=1,
                                                 not_sent=0, queued=0)])
    for word in ("memanga tracker", "cancelled", "undone", "Cancelled"):
        assert word not in everything


def test_no_secret_or_account_detail_in_events_logs_or_results(pulled, caplog):
    pulled.fake.script(MAL, "save", reply({"error": "bad_request", "message": BODY},
                                          400))
    with caplog.at_level(logging.DEBUG):
        rid, data = pulled.read()
        assert pulled.svc.sync_apply(rid, True, True, []) is True
        results = pulled.until(rid, ts.STEP_DONE)
        pulled.idle()
    text = json.dumps([pulled.events, data, [r.data for r in results]], default=str)
    reprs = " ".join(repr(r) for r in results) + repr(pulled.svc)
    notes = json.dumps([ts.notices(d, set()) for t, d in pulled.events
                        if t == ts.EVENT_FINISHED])
    for sentinel in (ANILIST_TOKEN, MAL_TOKENS.access, MAL_TOKENS.refresh,
                     ACCOUNT_NAME, str(ACCOUNT_IDS[ANILIST]), str(ACCOUNT_IDS[MAL]),
                     BODY):
        assert sentinel not in text, sentinel
        assert sentinel not in caplog.text, sentinel
        assert sentinel not in reprs and sentinel not in notes, sentinel
    pulled.assert_threads()


def test_a_failed_apply_is_told_as_unfinished_also_after_its_dialog_closed(
        pulled, monkeypatch):
    rid, _data = pulled.read()

    def broken(*args, **kwargs):
        raise RuntimeError("sentinel-engine-words")
    # The raise and the marks are stored, then the sending fails.
    monkeypatch.setattr(sync, "drain", broken)
    assert pulled.svc.sync_apply(rid, True, True, []) is True
    [result] = pulled.until(rid)
    assert (result.step, result.code) == (ts.STEP_FAILED, ts.INTERNAL)
    assert result.data == {"error": "RuntimeError", "phase": "apply"}
    assert "Part of it may have been applied" in tt.sync_failure_text(
        result.code, result.data)
    pulled.idle()
    [finished] = [d for d in pulled.finished() if d["reason"] == "sync"]
    assert (finished["request"], finished["error"]) == (rid, "RuntimeError")
    ntype, text, toast = ts.sync_closed_notice(finished)
    assert ntype == "error"
    assert text == ("Tracker sync did not finish (RuntimeError). Part of it may have "
                    "been applied. Read the trackers again to see what is left.")
    assert toast == "Tracker sync did not finish (details in Notifications)"
    assert "Tracker sync finished" not in text and "0 raised" not in text
    # Part of it was indeed applied: the raise is on disk.
    assert State(config_dir=pulled.root).library.get_read_elsewhere_upto("Pulled") == 50
    assert "sentinel-engine-words" not in json.dumps(pulled.events, default=str)
    pulled.assert_threads()


def test_a_read_with_nothing_to_do_is_kept(home, monkeypatch):
    monkeypatch.setattr(ts, "next_due", lambda config, state: 1_900_000_000.0)
    h = home(series("Planned", {ANILIST: 30001}), series("Unlisted", {ANILIST: 30002}))
    h.fake.add(ANILIST, 30001, "PLANNING", 0)
    config = h.files()["config.yaml"]
    h.read()
    h.idle()
    stored = State(config_dir=h.root).trackers
    snap = stored.get_snapshot("Planned", ANILIST)
    assert (snap["remote_progress"], snap["remote_status"]) == (0, "PLANNING")
    assert stored.get_snapshot("Unlisted", ANILIST) is None
    [data] = h.finished()
    assert (data["reason"], data["pairs"], data["raised"], data["error"]) == ("sync", [], 0, None)
    assert set(data["summary"]) == set(PROVIDERS)
    assert data["next_due"] == 1_900_000_000.0
    assert ts.notices(data, set()) == ([], None)
    assert h.files()["config.yaml"] == config
    assert h.fake.writes() == []
    h.assert_threads()


def test_a_read_that_cannot_be_saved_is_kept_for_the_next_save(home, monkeypatch, caplog):
    h = home(series("Planned", {ANILIST: 30001}))
    h.fake.add(ANILIST, 30001, "PLANNING", 0)

    def full(*args, **kwargs):
        raise OSError("sentinel-disk-words")
    monkeypatch.setattr(h.state, "save", full)
    _rid, data = h.read()
    h.idle()
    assert data["read"] == [ANILIST]
    assert h.svc._active is None and len(h.finished()) == 1
    assert "Tracker read not saved (OSError)" in caplog.text
    assert "sentinel-disk-words" not in caplog.text
    monkeypatch.undo()
    h.state.flush()
    stored = State(config_dir=h.root).trackers
    assert stored.record_state("Planned", ANILIST, 30001) == "snapshot"


def test_a_review_closed_without_apply_keeps_what_it_read(home):
    h = home(series("Planned", {ANILIST: 30001}), series("Ahead", {ANILIST: 30003}))
    h.upto("Ahead", 5)
    h.fake.add(ANILIST, 30001, "PLANNING", 0)
    h.fake.add(ANILIST, 30003, "CURRENT", 1)
    rid, _data = h.read()
    h.svc.cancel(rid)
    h.idle()
    stored = State(config_dir=h.root)
    assert stored.trackers.record_state("Planned", ANILIST, 30001) == "snapshot"
    assert stored.trackers.get_snapshot("Ahead", ANILIST)["remote_progress"] == 1
    assert stored.library.get_progress("Ahead") == 5
    assert (h.fake.writes(), h.finished()) == ([], [])
    rid, data = h.read()
    assert [(row["title"], row["send"]) for row in data["push"]] == [("Ahead", 5)], "still to send"


@pytest.fixture
def gone(home):
    """Two series that left the list after chapter 5, one with nothing
    more read here and one ahead, and one never listed: an update to
    review, and nothing to apply without a tick."""
    h = home(*(series(t, {MAL: i}) for t, i in GONE.items()))
    for title, value in (("Level", 5), ("Further", 6), ("Never", 7)):
        h.upto(title, value)
    for title in ("Level", "Further"):
        entry = RemoteEntry(MAL, GONE[title], "reading", 5, None, False, None, None)
        h.state.trackers.set_snapshot(title, MAL, snapshot_record(entry, FETCHED))
    h.state.save()
    return h


GONE = {"Level": 40001, "Further": 40002, "Never": 40003}


def told(h):
    return [d for t, d in h.pump() if t == "library_updated"]


def absent(h):
    store = State(config_dir=h.root).trackers
    return {t for t, i in GONE.items() if store.not_on_list_at(MAL, i)}


def test_a_review_closed_without_apply_keeps_what_is_not_on_the_list(gone):
    before = State(config_dir=gone.root)
    rid, _data = gone.read()
    assert absent(gone) == set(GONE)
    assert told(gone) == [{"action": "tracker_sync"}]
    gone.svc.cancel(rid)
    gone.idle()
    after = State(config_dir=gone.root)
    for title, media_id in GONE.items():
        assert after.library.get_progress(title) == before.library.get_progress(title)
        for read in (after.trackers.get_snapshot, after.trackers.get_pending):
            args = (title, MAL) if read == after.trackers.get_snapshot else (title, MAL, media_id)
            assert read(*args) == getattr(before.trackers, read.__name__)(*args)
    assert (gone.fake.writes(), gone.finished()) == ([], [])
    rid, _data = gone.read()
    assert {row.kind for row in gone.svc._active.slot.held} == {"add_again"}
    gone.assert_threads()


def test_a_review_closed_without_apply_drops_the_note_of_a_found_series(gone):
    rid, _data = gone.read()
    gone.svc.cancel(rid)
    gone.idle()
    gone.fake.add(MAL, GONE["Never"], "reading", 2)
    gone.read()
    assert absent(gone) == {"Level", "Further"}


def test_a_note_that_cannot_be_saved_still_opens_the_review(gone, monkeypatch, caplog):
    def full(*args, **kwargs):
        raise OSError("sentinel-disk-words")
    monkeypatch.setattr(gone.state, "save", full)
    _rid, data = gone.read()
    assert data["read"] == [MAL]
    assert "Tracker read not saved (OSError)" in caplog.text
    assert "sentinel-disk-words" not in caplog.text


def test_an_empty_a_failed_and_a_broken_read_release_the_request(home, monkeypatch):
    h = home(series("Level", {ANILIST: 30003}))
    h.upto("Level", 5)
    h.fake.add(ANILIST, 30003, "CURRENT", 5)

    # Nothing to send or raise: the read is the request's last result.
    rid = h.svc.sync_preview()
    [result] = h.until(rid, ts.STEP_PREVIEW)
    data = result.data
    assert data["read"] == [ANILIST]
    assert data["pull"] == data["push"] == data["held"] == []
    h.idle()
    assert h.svc._active is None and h.svc.take(rid) == []
    assert len(h.finished()) == 1
    h.events.clear()
    before = h.files()

    # No tracker answered: also the last result, with its note code.
    h.fake.script(ANILIST, "viewer", requests.ConnectionError("offline"))
    rid = h.svc.sync_preview()
    [result] = h.until(rid, ts.STEP_PREVIEW)
    assert result.data["read"] == [] and result.data["failed"] == [ANILIST]
    assert [n["code"] for n in result.data["notes"]] == [sync.NOTE_READ_FAILED]
    h.idle()
    assert h.svc._active is None

    # A read that breaks: failed, nothing claimed beyond the read.
    real = sync.preview

    def broken(*args, **kwargs):
        raise RuntimeError("sentinel-engine-words")
    monkeypatch.setattr(sync, "preview", broken)
    rid = h.svc.sync_preview()
    [result] = h.until(rid)
    assert (result.step, result.code) == (ts.STEP_FAILED, ts.INTERNAL)
    assert tt.sync_failure_text(result.code, result.data) == (
        "The read did not finish (RuntimeError). Nothing was changed.")
    h.idle()
    assert h.svc._active is None
    assert all(t not in (ts.EVENT_STARTED, ts.EVENT_FINISHED) for t, _d in h.events)
    assert h.files() == before
    monkeypatch.setattr(sync, "preview", real)
    rid = h.svc.sync_preview()
    [again] = h.until(rid, ts.STEP_PREVIEW)
    assert again.step == ts.STEP_PREVIEW  # not busy: the broken read let go
    h.assert_threads()


@pytest.mark.parametrize("stored, there, sent", [(50, 12, [13]), (13, 12, [13]), (50, 50, [])],
                         ids=["set back there", "one set back there", "still ahead there"])
def test_a_chapter_finished_after_a_closed_review_asks_the_tracker(home, stored, there, sent):
    h = home(series("Reading", {ANILIST: 30001}))
    h.upto("Reading", 12)
    h.fake.add(ANILIST, 30001, "CURRENT", stored)
    rid, data = h.read()
    assert [row["send"] for row in data["pull"]] == [stored]
    assert h.svc.cancel(rid)
    h.idle()

    h.fake.add(ANILIST, 30001, "CURRENT", there)
    h.state.mark_chapter_read("Reading", "13")
    assert h.svc.chapter_finished("Reading", ["13"]) is True
    h.idle()
    assert [body(call)["progress"] for call in h.fake.writes()] == sent
    assert h.pending("Reading", ANILIST) is None
