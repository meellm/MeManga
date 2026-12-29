"""Searching a tracker for a series' entry through the app's tracker
service, without a window.

The test thread plays the Qt thread. The providers are the engine tests'
fake, guarded so that every request must come from the tracker thread,
and the keyring is the guarded in-memory one. Clocks are fakes. Ids,
titles, names and tokens are invented.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from keyring.errors import KeyringLocked

from memanga.gui import tracker_service as ts
from memanga.gui import tracker_texts as tt
from memanga.state import State
from memanga.trackers import anilist
from memanga.trackers.model import ANILIST, MAL
from memanga.trackers.tokens import TokenStoreError

from test_trackers_sync import SENTINELS, body, reply, series

from .test_tracker_link_requests import held, keyring_calls, wait  # noqa: F401  (fixture)
from .test_tracker_service import _guards  # noqa: F401  (autouse fixture)
from .test_tracker_sync_requests import home, two_ahead  # noqa: F401  (fixture)

TITLE = "Read Along"
COVER = "https://cdn.example/read-along.jpg"
BODY = "sentinel-provider-body"


def al_media(media_id, name, form="MANGA", chapters=None, cover=None):
    """One AniList search item as the provider sends it."""
    return {"id": media_id, "idMal": None, "type": "MANGA", "format": form,
            "chapters": chapters, "isAdult": False, "synonyms": [],
            "title": {"userPreferred": name}, "coverImage": {"large": cover}}


def mal_node(media_id, name, form="manga", chapters=0, cover=None):
    """One MyAnimeList search row as the provider sends it."""
    node = {"id": media_id, "title": name, "media_type": form, "num_chapters": chapters}
    if cover is not None:
        node["main_picture"] = {"large": cover}
    return {"node": node}


def answered(h, rid):
    """Every result of ``rid`` up to its last one."""
    return h.until(rid, ts.STEP_FOUND)


def account(h, provider):
    return State(config_dir=h.root).trackers.get_account(provider)


# ── on the tracker thread, the answer, the bus ──────────────────────

@pytest.mark.parametrize("provider", [ANILIST, MAL])
def test_a_search_runs_on_the_tracker_thread_and_answers_found(home, provider):
    h = home(series(TITLE, {}))
    if provider == ANILIST:
        h.fake.found[ANILIST] = [al_media(30001, TITLE, "MANGA", 42, COVER),
                                 al_media(30002, f"{TITLE} (Light Novel)", "NOVEL")]
        kinds = ("MANGA", "NOVEL")
    else:
        h.fake.found[MAL] = [mal_node(40001, TITLE, "manga", 42, COVER),
                             mal_node(40002, f"{TITLE} (Light Novel)", "light_novel")]
        kinds = ("manga", "light_novel")
    first = 30001 if provider == ANILIST else 40001
    before = h.files()
    rid = h.svc.search(provider, TITLE)
    results = answered(h, rid)
    assert [(r.step, r.kind, r.code) for r in results] == [
        (ts.STEP_FOUND, ts.KIND_SEARCH, None)]
    assert results[0].data == {"provider": provider, "matches": [
        {"id": first, "titles": [TITLE], "format": kinds[0], "total": 42, "cover_url": COVER},
        {"id": first + 1, "titles": [f"{TITLE} (Light Novel)"], "format": kinds[1],
         "total": None, "cover_url": None},
    ]}
    [call] = h.fake.calls
    assert (call.provider, call.kind) == (provider, "search")
    if provider == ANILIST:
        assert body(call) == {"search": TITLE, "perPage": ts.SEARCH_LIMIT}
    else:
        query = parse_qs(urlsplit(call.url).query)
        assert (query["q"], query["limit"]) == ([TITLE], [str(ts.SEARCH_LIMIT)])
    h.idle()  # the bus event follows the result
    assert h.files() == before
    assert [d for t, d in h.events if t == ts.EVENT_REQUEST] == [{"request": rid}]
    assert {t for t, _d in h.events} == {ts.EVENT_REQUEST}
    h.assert_threads()


def test_a_short_text_answers_nothing_without_a_request(home):
    h = home(series("ab", {}))
    h.fake.found[MAL] = [mal_node(40001, "ab")]
    h.fake.found[ANILIST] = [al_media(30001, "ab")]
    for provider, text in ((MAL, "ab"), (ANILIST, "  ")):
        [result] = answered(h, h.svc.search(provider, text))
        assert (result.step, result.data) == (ts.STEP_FOUND, {"provider": provider,
                                                              "matches": []})
    assert h.fake.calls == []
    h.assert_threads()


def test_a_search_without_an_account_is_refused_before_any_keyring_read(home):
    h = home(series(TITLE, {}))
    h.state.trackers.disconnect(ANILIST)
    h.fake.found[ANILIST] = [al_media(30001, TITLE)]
    calls = keyring_calls(h)
    before = h.files()
    rid = h.svc.search(ANILIST, TITLE)
    [result] = answered(h, rid)
    assert (result.step, result.code, result.data) == (
        ts.STEP_FAILED, ts.NOT_CONNECTED, {"provider": ANILIST, "error": "FetchRefused"})
    assert h.fake.calls == [] and calls == []
    h.idle()
    assert h.files() == before
    assert tt.search_failure_text(result.code, ANILIST, result.data) == \
        "AniList is not connected."
    h.assert_threads()


def test_asking_takes_no_state_lock(home):
    # The Qt thread must never wait for a job that holds the library
    # locks: asking only queues; the job reads the account.
    h = home(series(TITLE, {}))
    h.fake.found[ANILIST] = [al_media(30001, TITLE)]
    taken, release = threading.Event(), threading.Event()

    def hold():
        with h.config._lock, h.state._lock:
            taken.set()
            release.wait(10)
    holder = threading.Thread(target=hold, name="sentinel-lock-holder")
    holder.start()
    try:
        assert taken.wait(5)
        start = time.monotonic()
        rid = h.svc.search(ANILIST, TITLE)
        assert time.monotonic() - start < 1.0
        assert h.svc.take(rid) == []  # nothing yet: the job waits for the lock
    finally:
        release.set()
        holder.join(5)
    [found] = answered(h, rid)
    assert found.step == ts.STEP_FOUND
    assert [m["id"] for m in found.data["matches"]] == [30001]
    h.assert_threads()


def test_a_search_while_paused_is_busy_and_works_after_resume(home):
    h = home(series(TITLE, {}))
    h.fake.found[ANILIST] = [al_media(30001, TITLE)]
    assert h.svc.pause() is True
    [result] = answered(h, h.svc.search(ANILIST, TITLE))
    assert (result.step, result.code, result.data) == (
        ts.STEP_FAILED, ts.BUSY, {"provider": ANILIST})
    assert h.fake.calls == []
    h.svc.resume()
    [result] = answered(h, h.svc.search(ANILIST, TITLE))
    assert result.step == ts.STEP_FOUND
    assert [m["id"] for m in result.data["matches"]] == [30001]


# ── every failure code from its cause ───────────────────────────────

def _internal(h, monkeypatch):
    def broken(self, *args, **kwargs):
        raise RuntimeError(BODY)
    monkeypatch.setattr(anilist.AniListClient, "search_manga", broken)


def _locked(h, monkeypatch):
    def refused(*_args):
        raise KeyringLocked("sentinel-backend-words")
    monkeypatch.setattr(h.keyring, "get_password", refused)


def _unsaved(h, monkeypatch):
    def full(*_args, **_kwargs):
        raise TokenStoreError("could not save the new sign-in")
    monkeypatch.setattr(anilist.AniListClient, "search_manga", full)


def _reauth(h, monkeypatch):
    h.state.trackers.update_account(MAL, auth_state="reauth_required")
    h.state.save()


def _mal_rejected(h, monkeypatch):
    # The token is rejected, and so is the refresh that follows.
    h.fake.script(MAL, "search", reply({"error": "invalid_token"}, 401))
    h.fake.script(MAL, "token", reply({"error": "invalid_grant"}, 400))


# name -> (tracker, code, a request is sent, the cause)
FAILURES = {
    "rate_limited": (ANILIST, ts.TRY_LATER, True, lambda h, m: h.fake.script(
        ANILIST, "search", reply({}, 429, {"Retry-After": "60"}))),
    "offline": (ANILIST, ts.UNREACHABLE, True, lambda h, m: h.fake.script(
        ANILIST, "search", requests.ConnectionError("offline"))),
    "invalid_token": (ANILIST, ts.SIGN_IN, True, lambda h, m: h.fake.script(
        ANILIST, "search", reply({"errors": [{"message": "Invalid token", "status": 400}],
                                  "data": None}, 400))),
    "mal_rejected": (MAL, ts.SIGN_IN, True, _mal_rejected),
    "malformed": (ANILIST, ts.REQUEST_FAILED, True, lambda h, m: h.fake.script(
        ANILIST, "search", reply({"data": {"Page": None}, "note": BODY}))),
    "token_gone": (ANILIST, ts.SIGN_IN, False, lambda h, m: h.keyring.values.clear()),
    "locked": (ANILIST, ts.STORE_UNREAD, False, _locked),
    "disk_full": (ANILIST, ts.UNREACHABLE, False, _unsaved),
    "reauth_required": (MAL, ts.SIGN_IN, False, _reauth),
    "internal": (ANILIST, ts.INTERNAL, False, _internal),
}


@pytest.mark.parametrize("name", list(FAILURES))
def test_every_search_failure_has_its_code(home, monkeypatch, name):
    provider, code, sends, cause = FAILURES[name]
    h = home(series(TITLE, {}))
    cause(h, monkeypatch)
    before = h.files()
    block = account(h, provider)
    [result] = answered(h, h.svc.search(provider, TITLE))
    assert (result.step, result.code) == (ts.STEP_FAILED, code)
    assert set(result.data) == {"provider", "error"}
    assert result.data["provider"] == provider
    assert result.data["error"].isidentifier()
    assert bool(h.fake.of(provider, "search")) is sends
    h.idle()
    assert h.files() == before
    assert account(h, provider) == block
    text = tt.search_failure_text(result.code, provider, result.data)
    assert tt.label(provider) in text or text == tt.SYNC_BUSY
    assert BODY not in text and "available" not in text
    h.assert_threads()


def test_every_search_sentence():
    data = {"provider": ANILIST, "error": "Permanent"}
    assert {code: tt.search_failure_text(code, ANILIST, data) for code in (
        "not_connected", "sign_in", "settings", "try_later", "unreachable", "busy",
        "request_failed", "internal")} == {
        "not_connected": "AniList is not connected.",
        "sign_in": "AniList needs a new sign-in. Reconnect it in Settings → Trackers.",
        "settings": "AniList cannot be used with the saved client ID.",
        "try_later": "AniList asked MeManga to wait. Try again later.",
        "unreachable": "AniList could not be reached.",
        "busy": "Another tracker action is in progress.",
        "request_failed": "AniList could not be searched (Permanent).",
        "internal": "AniList could not be searched (Permanent).",
    }
    assert tt.search_failure_text("sign_in", MAL, {}).startswith("MyAnimeList ")
    assert tt.search_failure_text(None, MAL, {}) == "MyAnimeList could not be searched (error)."


# ── not one of the "one action at a time" requests ──────────────────

def test_a_search_never_makes_another_request_busy(home, held):
    # "Pulled" gives the sync read a plan (a raise from AniList and the
    # MyAnimeList send it leads to), so the sync request stays open.
    h = home(series(TITLE, {}), series("Pulled", {ANILIST: 30001, MAL: 40001}))
    h.upto("Pulled", 12)
    h.fake.add(ANILIST, 30001, "CURRENT", 50)
    h.fake.add(MAL, 40001, "reading", 40)
    h.fake.found[ANILIST] = [al_media(30001, TITLE)]
    h.fake.found[MAL] = [mal_node(40001, TITLE)]
    svc = h.svc

    # A link asked while a search is on the wire.
    h.fake.gate.clear()
    h.fake.started.clear()
    search = svc.search(ANILIST, TITLE)
    assert h.fake.started.wait(5)
    assert svc.account_active is False
    link = svc.link(TITLE, ANILIST, "30009")
    h.fake.gate.set()
    assert answered(h, search)[-1].step == ts.STEP_FOUND
    assert wait(h, link)[-1].step == ts.STEP_LINKED
    h.idle()

    # A search asked while a link job is held.
    held.gate.clear()
    held.inside.clear()
    unlink = svc.unlink(TITLE, ANILIST)
    assert held.inside.wait(5)
    search = svc.search(MAL, TITLE)
    held.gate.set()
    assert wait(h, unlink)[-1].step == ts.STEP_UNLINKED
    [found] = answered(h, search)
    assert [m["id"] for m in found.data["matches"]] == [40001]
    h.idle()

    # A search while a sync read is open: the sync stays open, and its
    # Apply still finds the read current.
    sync_rid, data = h.read()
    assert data["pull"] and data["push"]  # a plan: the request is open
    [found] = answered(h, svc.search(ANILIST, TITLE))
    assert found.step == ts.STEP_FOUND
    assert svc._active is not None and svc._active.rid == sync_rid
    [refused] = h.until(svc.link(TITLE, ANILIST, "30009"))
    assert refused.code == ts.BUSY  # the sync, not the search, holds it

    # A search asked while that Apply runs waits for it and stops nothing.
    h.fake.gate.clear()
    h.fake.started.clear()
    assert svc.sync_apply(sync_rid, True, True, []) is True
    assert h.fake.started.wait(5)
    search = svc.search(ANILIST, TITLE)
    assert svc._interrupt.is_set() is False
    h.fake.gate.set()
    done = h.until(sync_rid, ts.STEP_DONE)[-1]
    assert done.step == ts.STEP_DONE and done.data["stopped"] is False
    assert answered(h, search)[-1].step == ts.STEP_FOUND
    assert svc._active is None
    h.idle()

    # A search while an import plan is open: the plan stays usable.
    imp = svc.import_fetch([ANILIST])
    h.until(imp, ts.STEP_PLAN)
    [found] = answered(h, svc.search(ANILIST, TITLE))
    assert found.step == ts.STEP_FOUND
    assert svc.import_session(imp) is not None
    svc.cancel(imp)
    h.idle()
    h.assert_threads()


def test_cancel_drops_a_waiting_search_and_discards_a_running_one(home):
    h = home(series(TITLE, {}))
    h.fake.found[ANILIST] = [al_media(30001, TITLE)]
    h.fake.gate.clear()
    h.fake.started.clear()
    running = h.svc.search(ANILIST, TITLE)
    assert h.fake.started.wait(5)
    waiting = h.svc.search(ANILIST, TITLE)
    assert h.svc.cancel(waiting) is True
    assert h.svc.cancel(running) is True
    h.fake.gate.set()
    h.idle()
    assert h.svc.take(running) == [] == h.svc.take(waiting)
    assert len(h.fake.of(ANILIST, "search")) == 1
    assert [d for t, d in h.events if t == ts.EVENT_REQUEST] == []


def test_a_search_leaves_a_running_drain_and_goes_before_a_waiting_one(home):
    h = two_ahead(home)
    for title in ("First", "Second"):
        h.mark(title, ANILIST)
    h.fake.found[ANILIST] = [al_media(30009, TITLE)]
    h.fake.gate.clear()
    h.fake.started.clear()
    assert h.svc.request_drain("timer")
    assert h.fake.started.wait(5)
    assert h.svc.request_drain("check")  # waits behind the running one
    rid = h.svc.search(ANILIST, TITLE)
    assert [job[0] for job in h.svc._jobs] == [ts.SEARCH, ts.DRAIN_ALL]
    assert h.svc._interrupt.is_set() is False
    h.fake.gate.set()
    assert answered(h, rid)[-1].step == ts.STEP_FOUND
    h.idle()
    [drained, *_rest] = h.finished()
    assert drained["skipped"] is None
    assert {p["title"]: p["outcome"] for p in drained["pairs"]} == {
        "First": "sent", "Second": "sent"}
    order = [("search" if t == ts.EVENT_REQUEST else t) for t, _d in h.events
             if t in (ts.EVENT_STARTED, ts.EVENT_FINISHED, ts.EVENT_REQUEST)]
    assert order == [ts.EVENT_STARTED, ts.EVENT_FINISHED, "search",
                     ts.EVENT_STARTED, ts.EVENT_FINISHED]
    kinds = [c.kind for c in h.fake.calls]
    assert kinds.count("search") == 1 and "save" in kinds[:kinds.index("search")]
    h.assert_threads()


def test_a_search_does_not_wait_out_a_long_pause(home):
    h = home(series(TITLE, {}))
    h.fake.script(ANILIST, "search", reply({}, 429, {"Retry-After": "60"}))
    [first] = answered(h, h.svc.search(ANILIST, TITLE))
    assert first.code == ts.TRY_LATER
    start = h.clock.now
    [second] = answered(h, h.svc.search(ANILIST, TITLE))
    assert (second.step, second.code) == (ts.STEP_FAILED, ts.TRY_LATER)
    assert len(h.fake.of(ANILIST, "search")) == 1
    assert h.clock.now - start < 60
    assert all(seconds <= ts.SEARCH_MAX_WAIT for seconds in h.clock.slept)


def test_shutdown_with_a_waiting_search_delivers_nothing(home):
    h = two_ahead(home)
    h.mark("First", ANILIST)
    h.fake.gate.clear()
    h.fake.started.clear()
    assert h.svc.request_drain("timer")
    assert h.fake.started.wait(5)
    rid = h.svc.search(ANILIST, TITLE)
    start = time.monotonic()
    h.svc.shutdown(0.5)
    assert time.monotonic() - start < 1.5
    h.fake.gate.set()
    h.svc._thread.join(5)
    assert h.svc.take(rid) == []
    assert {"request": rid} not in [d for t, d in h.pump() if t == ts.EVENT_REQUEST]
    assert h.fake.of(ANILIST, "search") == []


# ── no token, name or account id anywhere ───────────────────────────

def test_no_token_or_account_detail_in_results_events_or_logs(home, caplog):
    caplog.set_level(logging.DEBUG)
    h = home(series(TITLE, {}))
    h.fake.found[ANILIST] = [al_media(30001, TITLE)]
    h.fake.found[MAL] = [mal_node(40001, TITLE)]
    results = []
    for provider in (ANILIST, MAL):
        results += answered(h, h.svc.search(provider, TITLE))
    FAILURES["malformed"][3](h, None)
    results += answered(h, h.svc.search(ANILIST, TITLE))
    FAILURES["offline"][3](h, None)
    results += answered(h, h.svc.search(ANILIST, TITLE))
    _mal_rejected(h, None)
    results += answered(h, h.svc.search(MAL, TITLE))
    h.idle()
    assert [r.code for r in results] == [None, None, ts.REQUEST_FAILED, ts.UNREACHABLE,
                                         ts.SIGN_IN]
    seen = " ".join([repr(r) + json.dumps(r.data) for r in results]
                    + [repr(e) for e in h.pump()] + [caplog.text]
                    + [repr(req) for req in h.svc._requests.values()])
    for secret in (*SENTINELS, BODY):
        assert secret not in seen
    assert account(h, ANILIST) is not None and account(h, MAL) is not None


def test_search_rejects_an_unknown_tracker(home):
    h = home(series(TITLE, {}))
    with pytest.raises(ValueError):
        h.svc.search("kitsu", TITLE)
    assert h.svc._requests == {} and h.svc._thread is None
