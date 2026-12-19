"""Link and Unlink through the app's tracker service, without a window.

The test thread plays the Qt thread. The providers are the engine tests'
fake, guarded so that a request could only come from the tracker thread,
and the keyring is the guarded in-memory one; Link and Unlink must use
neither. Ids, titles, names and tokens are invented.
"""

from __future__ import annotations

import json
import logging
import threading
import time

import pytest

from memanga.gui import tracker_service as ts
from memanga.state import State
from memanga.trackers import importer
from memanga.trackers.model import ANILIST, MAL, RemoteEntry, snapshot_record

from test_trackers_sync import ANILIST_TOKEN, FETCHED, SENTINELS, series

from .test_tracker_service import _guards  # noqa: F401  (autouse fixture)
from .test_tracker_sync_requests import home, two_ahead  # noqa: F401  (fixture)

TITLE = "Read Along"
LINKED = (ts.STEP_LINKED, ts.STEP_UNLINKED)


def wait(h, rid):
    """Every result of ``rid`` up to its last one."""
    return h.until(rid, *LINKED)


def config_entry(h, title=TITLE):
    raw = (h.root / "config.yaml").read_text()
    import yaml
    for entry in yaml.safe_load(raw).get("manga") or []:
        if entry.get("title") == title:
            return entry
    return None


def stored(h, title=TITLE):
    """The series' raw tracker records on disk."""
    data = json.loads((h.root / "state.json").read_text())
    return (data.get("manga", {}).get(title) or {}).get("tracker_sync") or {}


def seed_linked(h, media_id=30001, progress=5):
    """``TITLE`` linked on AniList, with a stored entry and a waiting mark."""
    remote = RemoteEntry(ANILIST, media_id, "CURRENT", progress, None, False, None, None)
    h.state.trackers.set_snapshot(TITLE, ANILIST, snapshot_record(remote, FETCHED))
    h.state.trackers.set_pending(TITLE, ANILIST, media_id,
                                 {"since": "2026-11-28T10:00:00+00:00",
                                  "state": "pending", "attempts": 0})
    h.state.save()


def keyring_calls(h):
    calls = []
    check = h.keyring._check

    def counted():
        calls.append(threading.current_thread().name)
        check()
    h.keyring._check = counted
    return calls


class Held:
    """``importer.link`` / ``unlink`` wrapped: the thread that ran them is
    recorded, and ``gate`` holds them while clear."""

    def __init__(self, monkeypatch):
        self.threads = []
        self.gate = threading.Event()
        self.gate.set()
        self.inside = threading.Event()
        for name in ("link", "unlink"):
            original = getattr(importer, name)

            def wrapped(*args, _original=original, **kwargs):
                self.threads.append(threading.current_thread().name)
                self.inside.set()
                assert self.gate.wait(10)
                return _original(*args, **kwargs)
            monkeypatch.setattr(importer, name, wrapped)


@pytest.fixture
def held(monkeypatch):
    found = Held(monkeypatch)
    yield found
    found.gate.set()


# ── on the tracker thread, the steps, the bus ───────────────────────

def test_link_and_unlink_run_on_the_tracker_thread(home, held):
    h = home(series(TITLE, {}))
    rid = h.svc.link(TITLE, ANILIST, "https://anilist.co/manga/30001/read-along")
    results = wait(h, rid)
    assert [r.step for r in results] == [ts.STEP_SAVING, ts.STEP_LINKED]
    assert {r.kind for r in results} == {ts.KIND_LINK}
    assert results[-1].data == {"id": 30001, "changed": True, "replaced": None}
    assert config_entry(h)["trackers"] == {ANILIST: {"id": 30001}}

    rid2 = h.svc.unlink(TITLE, ANILIST)
    results = wait(h, rid2)
    assert [r.step for r in results] == [ts.STEP_SAVING, ts.STEP_UNLINKED]
    assert results[-1].data == {"removed": True}
    assert "trackers" not in config_entry(h)
    assert held.threads == [ts.THREAD_NAME, ts.THREAD_NAME]

    h.idle()  # the bus event follows the result
    events = h.pump()
    requests_ = [d for t, d in events if t == ts.EVENT_REQUEST]
    assert all(d.keys() == {"request"} for d in requests_)
    assert {d["request"] for d in requests_} == {rid, rid2}
    updates = [d for t, d in events if t == "library_updated"]
    assert updates == [{"action": "tracker_link", "title": TITLE}] * 2
    h.assert_threads()


# ── every failure code from its cause, nothing written ──────────────

def _ref(h):
    return h.svc.link(TITLE, ANILIST, "https://anilist.co/anime/30001")


def _other_id(h):
    h.config.update_manga(TITLE, lambda e: e.__setitem__("trackers", {ANILIST: {"id": 30001}}))
    return h.svc.link(TITLE, ANILIST, "30002")


def _owner(h):
    return h.svc.link(TITLE, ANILIST, "30005")


def _changed(h):
    h.config.update_manga(TITLE, lambda e: e.__setitem__("trackers", {ANILIST: {"id": 30001}}))
    return h.svc.link(TITLE, ANILIST, "30002", replace_id=39999)


def _gone(h):
    return h.svc.link("Not Here", ANILIST, "30002")


def _load_error(h):
    h.config.load_error = "broken for the test"
    return h.svc.link(TITLE, ANILIST, "30002")


def _files(h, monkeypatch):
    def refuse(_path):
        raise OSError(5, "unreadable")
    monkeypatch.setattr(importer, "_read_bytes", refuse)
    return h.svc.link(TITLE, ANILIST, "30002")


def _raising(error):
    def make(h, monkeypatch):
        def fail(*_a, **_k):
            raise error
        monkeypatch.setattr(importer, "link", fail)
        return h.svc.link(TITLE, ANILIST, "30002")
    return make


FAILURES = {
    ts.REF: lambda h, _m: _ref(h),
    ts.OTHER_ID: lambda h, _m: _other_id(h),
    ts.OWNER: lambda h, _m: _owner(h),
    ts.CHANGED: lambda h, _m: _changed(h),
    ts.GONE: lambda h, _m: _gone(h),
    ts.LOAD_ERROR: lambda h, _m: _load_error(h),
    ts.FILES: _files,
    ts.ROLLBACK_STATE: _raising(importer.RollbackFailed("x", file="state")),
    ts.ROLLBACK_CONFIG: _raising(importer.RollbackFailed("x", file="config")),
    ts.INTERNAL: _raising(RuntimeError("boom")),
}


@pytest.mark.parametrize("code", list(FAILURES))
def test_each_failure_from_its_cause_writes_nothing(home, monkeypatch, code):
    h = home(series(TITLE, {}), series("Other", {ANILIST: 30005}))
    before = None
    if code not in (ts.OTHER_ID, ts.CHANGED):
        before = h.files()
    rid = FAILURES[code](h, monkeypatch)
    if before is None:  # the setup itself saved the config
        before = {name: (h.root / name).read_bytes() for name in ("config.yaml", "state.json")}
    results = wait(h, rid)
    last = results[-1]
    assert last.step == ts.STEP_FAILED and last.code == code
    assert h.files() == before
    h.idle()
    if code == ts.REF:
        assert last.data == {"text": "That is an anime page; give the AniList manga page."}
        assert "anime/30001" not in repr(last.data)
    elif code == ts.OTHER_ID:
        assert last.data == {"existing_id": 30001, "id": 30002}
    elif code == ts.OWNER:
        assert last.data == {"owner": "Other"}
    elif code in (ts.ROLLBACK_STATE, ts.ROLLBACK_CONFIG):
        assert last.data == {"error": "RollbackFailed"}
    elif code == ts.INTERNAL:
        assert last.data == {"error": "RuntimeError"}
    assert not [d for t, d in h.pump() if t == "library_updated"]


def test_a_refused_unlink_and_nothing_to_unlink(home):
    h = home(series(TITLE, {}))
    [*_, last] = wait(h, h.svc.unlink("Not Here", MAL))
    assert (last.step, last.code) == (ts.STEP_FAILED, ts.GONE)
    before = h.files()
    [*_, last] = wait(h, h.svc.unlink(TITLE, MAL))
    assert (last.step, last.data) == (ts.STEP_UNLINKED, {"removed": False})
    assert h.files() == before
    h.idle()
    assert not [d for t, d in h.pump() if t == "library_updated"]


# ── replace ─────────────────────────────────────────────────────────

def test_replace_drops_the_old_entry_and_mark_and_a_late_mark_is_not_read(home):
    h = home(series(TITLE, {ANILIST: 30001}))
    seed_linked(h)
    assert set(stored(h)[ANILIST]) >= {"pending", "remote_progress"}
    [*_, asked] = wait(h, h.svc.link(TITLE, ANILIST, "30002"))
    assert (asked.code, asked.data) == (ts.OTHER_ID, {"existing_id": 30001, "id": 30002})
    [*_, done] = wait(h, h.svc.link(TITLE, ANILIST, "30002", replace_id=30001))
    assert done.data == {"id": 30002, "changed": True, "replaced": 30001}
    assert config_entry(h)["trackers"] == {ANILIST: {"id": 30002}}
    assert ANILIST not in stored(h)
    # A finish mark for the old id, set late, is never read for the new link.
    h.state.trackers.set_pending(TITLE, ANILIST, 30001,
                                 {"since": "2026-11-28T10:00:00+00:00",
                                  "state": "pending", "attempts": 0})
    assert h.state.trackers.get_pending(TITLE, ANILIST, 30002) is None
    assert ts.summary(h.config, h.state)[ANILIST]["pending"] == 0
    # The same id again: nothing to change.
    before = h.files()
    [*_, same] = wait(h, h.svc.link(TITLE, ANILIST, "30002"))
    assert same.data == {"id": 30002, "changed": False, "replaced": None}
    assert h.files() == before


# ── offline, nothing sent, nothing marked ───────────────────────────

def test_link_and_unlink_are_offline(home):
    h = home({"title": TITLE, "status": "plan", "mode": "manual", "sources": []})
    h.upto(TITLE, 9)
    calls = keyring_calls(h)
    requests_before = len(h.fake.calls)
    entry_before = config_entry(h)
    wait(h, h.svc.link(TITLE, MAL, "https://myanimelist.net/manga/40001"))
    entry = config_entry(h)
    assert entry["trackers"] == {MAL: {"id": 40001}}
    assert {k: v for k, v in entry.items() if k != "trackers"} == entry_before
    assert stored(h) == {}  # no stored entry, no mark
    assert h.state.trackers.get_pending(TITLE, MAL, 40001) is None
    wait(h, h.svc.unlink(TITLE, MAL))
    assert config_entry(h) == entry_before
    h.idle()
    assert len(h.fake.calls) == requests_before and calls == []
    kinds = {t for t, _d in h.pump()}
    assert not kinds & {ts.EVENT_STARTED, ts.EVENT_FINISHED, ts.EVENT_ACCOUNTS_CHANGED}
    assert list(h.svc._jobs) == []
    h.assert_threads()


# ── one tracker action at a time ────────────────────────────────────

def test_one_tracker_action_at_a_time_with_a_link(home, held):
    h = home(series(TITLE, {}), series("Pulled", {ANILIST: 30001}))
    h.upto("Pulled", 12)
    h.fake.add(ANILIST, 30001, "CURRENT", 50)
    svc = h.svc

    def refused(rid):
        [result] = h.until(rid)
        return result.code == ts.BUSY

    # A link against an open sign-in, connect, disconnect, sync and import.
    sign_in = svc.begin_mal(listen=False)
    h.until(sign_in, ts.STEP_STARTED)
    assert refused(svc.link(TITLE, ANILIST, "30009"))
    svc.cancel(sign_in)
    h.idle()
    svc._signin_thread.join(5)

    h.fake.gate.clear()
    h.fake.started.clear()
    connect = svc.connect_anilist(ANILIST_TOKEN)
    assert h.fake.started.wait(5)
    assert refused(svc.link(TITLE, ANILIST, "30009"))
    svc.cancel(connect)
    h.fake.gate.set()
    h.idle()

    h.keyring.gate.clear()
    h.keyring.started.clear()
    gone = svc.disconnect(MAL)
    assert h.keyring.started.wait(5)
    assert refused(svc.unlink(TITLE, ANILIST))
    h.keyring.gate.set()
    h.until(gone, ts.STEP_DISCONNECTED)
    h.idle()

    sync_rid, _data = h.read()
    assert refused(svc.link(TITLE, ANILIST, "30009"))
    svc.cancel(sync_rid)
    h.idle()

    imp = svc.import_fetch([ANILIST])
    h.until(imp, ts.STEP_PLAN)
    assert refused(svc.link(TITLE, ANILIST, "30009"))
    svc.cancel(imp)
    h.idle()

    # Against a link that waits: a second link, an unlink, a sync, an
    # import, a sign-in, a connect, a disconnect.
    held.gate.clear()
    held.inside.clear()
    first = svc.link(TITLE, ANILIST, "30009")
    assert held.inside.wait(5)
    for other in (svc.link(TITLE, MAL, "40009"), svc.unlink(TITLE, ANILIST),
                  svc.sync_preview(), svc.import_fetch([ANILIST]),
                  svc.begin_mal(listen=False), svc.connect_anilist(ANILIST_TOKEN),
                  svc.disconnect(ANILIST)):
        assert refused(other)
    held.gate.set()
    assert wait(h, first)[-1].step == ts.STEP_LINKED

    # While the service is paused.
    assert svc.pause() is True
    assert refused(svc.link(TITLE, MAL, "40009"))
    svc.resume()
    h.assert_threads()


# ── front of the queue, cancel until it starts ──────────────────────

def test_a_link_ends_a_running_drain_between_series_then_runs(home):
    h = two_ahead(home)
    for title in ("First", "Second"):
        h.mark(title, ANILIST)
    h.fake.gate.clear()
    h.fake.started.clear()
    assert h.svc.request_drain("timer")
    assert h.fake.started.wait(5)
    rid = h.svc.link("First", MAL, "40001")
    h.fake.gate.set()
    assert wait(h, rid)[-1].step == ts.STEP_LINKED
    h.idle()
    [drained] = h.finished()
    outcomes = {p["title"]: p["outcome"] for p in drained["pairs"]}
    assert outcomes == {"First": "sent", "Second": "waiting"}
    mark = h.pending("Second", ANILIST)
    assert (mark["state"], mark["attempts"]) == ("pending", 0)
    h.assert_threads()


def test_an_unlink_behind_a_running_drain_leaves_no_link_on_disk(home):
    # As right after a connect: the update it asked for runs, an unlink
    # comes. Once "unlinked" is posted the file holds no link, and the end
    # of the drain writes none back.
    h = two_ahead(home)
    for title in ("First", "Second"):
        h.mark(title, ANILIST)
    h.fake.gate.clear()
    h.fake.started.clear()
    assert h.svc.request_drain("timer")
    assert h.fake.started.wait(5)
    rid = h.svc.unlink("First", ANILIST)
    h.fake.gate.set()
    [*_, done] = wait(h, rid)
    assert (done.step, done.data) == (ts.STEP_UNLINKED, {"removed": True})
    assert "trackers" not in config_entry(h, "First")
    assert config_entry(h, "Second")["trackers"] == {ANILIST: {"id": 30002}}
    assert ANILIST not in stored(h, "First")
    after_unlink = (h.root / "config.yaml").read_bytes()
    h.idle()
    assert h.finished(), "the drain did not end"
    assert (h.root / "config.yaml").read_bytes() == after_unlink
    assert ANILIST not in stored(h, "First")
    h.assert_threads()


def test_cancel_before_the_job_starts_writes_nothing(home):
    h = two_ahead(home)
    h.mark("First", ANILIST)
    h.fake.gate.clear()
    h.fake.started.clear()
    assert h.svc.request_drain("timer")
    assert h.fake.started.wait(5)
    config_before = (h.root / "config.yaml").read_bytes()
    rid = h.svc.link("First", MAL, "40001")
    assert h.svc.cancel(rid) is True
    h.fake.gate.set()
    h.idle()
    assert h.svc.take(rid) == []
    assert (h.root / "config.yaml").read_bytes() == config_before
    assert h.svc._active is None  # free again
    [*_, done] = wait(h, h.svc.link("First", MAL, "40001"))
    assert done.step == ts.STEP_LINKED


def test_cancel_after_it_started_is_refused_and_the_result_comes(home, monkeypatch):
    h = home(series(TITLE, {}), series("Pulled", {ANILIST: 30001}))
    h.upto("Pulled", 12)
    h.mark("Pulled", ANILIST)
    h.fake.add(ANILIST, 30001, "CURRENT", 1)
    # Held where the job has started (``saving``) but holds no library
    # lock yet, so the test thread can still read the state meanwhile.
    gate, inside = threading.Event(), threading.Event()
    parse = importer.parse_media_ref

    def held_parse(*args, **kwargs):
        inside.set()
        assert gate.wait(10)
        return parse(*args, **kwargs)
    monkeypatch.setattr(importer, "parse_media_ref", held_parse)
    rid = h.svc.link(TITLE, ANILIST, "30009")
    try:
        assert inside.wait(5)
        assert h.svc.cancel(rid) is False
        # An automatic drain asked meanwhile waits for the job, then runs.
        assert h.svc.request_drain("timer")
    finally:
        gate.set()
    results = wait(h, rid)
    assert [r.step for r in results] == [ts.STEP_SAVING, ts.STEP_LINKED]
    h.idle()
    assert h.finished(), "the drain asked during the link did not run"
    h.assert_threads()


# ── shutdown ────────────────────────────────────────────────────────

def test_shutdown_with_a_queued_link_delivers_nothing(home):
    h = two_ahead(home)
    h.mark("First", ANILIST)
    h.fake.gate.clear()
    h.fake.started.clear()
    assert h.svc.request_drain("timer")
    assert h.fake.started.wait(5)
    config_before = (h.root / "config.yaml").read_bytes()
    rid = h.svc.link("First", MAL, "40001")
    start = time.monotonic()
    h.svc.shutdown(0.5)
    assert time.monotonic() - start < 1.5
    h.fake.gate.set()
    h.svc._thread.join(5)
    assert h.svc.take(rid) == []
    events = h.pump()
    assert {"request": rid} not in [d for t, d in events if t == ts.EVENT_REQUEST]
    assert not [d for t, d in events if t == "library_updated"]
    assert (h.root / "config.yaml").read_bytes() == config_before


# ── no typed text, token, name or account id anywhere ───────────────

def test_no_secret_or_typed_text_anywhere(home, caplog):
    caplog.set_level(logging.DEBUG)
    h = home(series(TITLE, {}))
    typed_bad = "sentinel-typed-text"
    typed_good = "https://anilist.co/manga/30001/sentinel-typed-page"
    results = []
    # One after the other: a request sent while another is open is busy.
    for start in (lambda: h.svc.link(TITLE, ANILIST, typed_bad),
                  lambda: h.svc.link(TITLE, ANILIST, typed_good),
                  lambda: h.svc.unlink(TITLE, ANILIST)):
        results += wait(h, start())
        h.idle()
    assert [r.step for r in results if r.step != ts.STEP_SAVING] == [
        ts.STEP_FAILED, ts.STEP_LINKED, ts.STEP_UNLINKED]
    seen = " ".join([repr(r) + repr(r.data) for r in results]
                    + [repr(e) for e in h.pump()] + [caplog.text]
                    + [repr(req) for req in h.svc._requests.values()])
    for secret in (typed_bad, typed_good, "sentinel-typed-page", *SENTINELS):
        assert secret not in seen
    # The request forgets the text once the job has read it.
    assert all(req.text is None for req in h.svc._requests.values())
    assert State(config_dir=h.root).trackers.get_account(ANILIST) is not None
