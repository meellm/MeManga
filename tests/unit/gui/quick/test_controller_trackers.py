"""The controller's tracker triggers, close order and the "read elsewhere"
resolution after a check.

Requests are faked at the requests boundary (provider requests must come
from the tracker thread) and tokens live in an in-memory keyring. Ids,
titles and tokens are invented.
"""

from __future__ import annotations

import io
import json
import threading
import time
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
import requests
from requests.structures import CaseInsensitiveDict

from memanga.gui import tracker_service
from memanga.gui.quick.core.controller import AppController
from memanga.trackers.tokens import Tokens

from .conftest import FakeNetwork, FakeToasts, FakeTrackers, FakeWorker

TITLE = "Reading Here"
OTHER = "Read Elsewhere"
ACCOUNTS = {"anilist": 818181, "mal": 828282}
CIDS = {"anilist": "3" * 32, "mal": "4" * 32}


def _reply(payload, status=200):
    resp = requests.Response()
    resp.status_code = status
    resp.headers = CaseInsensitiveDict({"Content-Type": "application/json"})
    resp.raw = io.BytesIO(json.dumps(payload).encode())
    return resp


class Remote:
    """AniList entry 30001 only; ``gate`` holds provider requests while
    clear. Other hosts get 404."""

    def __init__(self):
        self.calls = []
        self.violations = []
        self.gate = threading.Event()
        self.gate.set()
        self.started = threading.Event()

    def request(self, method, url, **kwargs):
        if urlsplit(url).hostname != "graphql.anilist.co":
            return _reply({}, 404)
        thread = threading.current_thread()
        if thread.name != tracker_service.THREAD_NAME or thread is threading.main_thread():
            self.violations.append(thread.name)
        self.calls.append(kwargs["json"]["query"].split("(")[0])
        self.started.set()
        self.gate.wait(10)
        record = {"id": 39001, "userId": ACCOUNTS["anilist"], "mediaId": 30001,
                  "status": "CURRENT", "progress": 5, "updatedAt": 1_700_000_100,
                  "media": {"id": 30001, "type": "MANGA", "chapters": None}}
        return _reply({"data": {"MediaList": record}})


class Keyring:
    def __init__(self):
        self.values = {}

    def get_password(self, service, key):
        return self.values.get((service, key))

    def set_password(self, service, key, value):
        self.values[(service, key)] = value

    def delete_password(self, service, key):
        self.values.pop((service, key), None)


@pytest.fixture
def tracker_home(isolated_home, monkeypatch):
    """Two series (one linked to AniList, one with progress read
    elsewhere), AniList connected, short trigger delays."""
    from memanga.config import Config
    from memanga.state import State
    from memanga.trackers import http, tokens
    from memanga.trackers.tokens import TokenStore

    monkeypatch.setattr(tracker_service, "START_DELAY_MS", 200)
    monkeypatch.setattr(tracker_service, "ONLINE_DELAY_MS", 100)
    root = isolated_home / ".config" / "memanga"
    config = Config(config_dir=root)
    config.set("gui.network_check", False)
    config.set("gui.auto_check", False)
    config.set("gui.mangadex_cover_fallback", False)
    config.set("manga", [
        {"title": TITLE, "status": "reading", "mode": "manual", "sources": [],
         "trackers": {"anilist": {"id": 30001}}},
        {"title": OTHER, "status": "reading", "mode": "manual", "sources": [],
         "trackers": {"anilist": {"id": 30002}}},
    ])
    config.save()
    state = State(config_dir=root)
    state.trackers.connect_account("anilist", ACCOUNTS["anilist"], "sentinel-name",
                                   connection_id=CIDS["anilist"], auth_state="ok")
    state.library.raise_read_elsewhere_upto(OTHER, 10)
    state.save()
    keyring = Keyring()
    monkeypatch.setattr(tokens, "_system_keyring", lambda: keyring)
    TokenStore(root).save("anilist", CIDS["anilist"], Tokens("sentinel.window.token"))
    remote = Remote()
    monkeypatch.setattr(requests, "Session",
                        lambda: SimpleNamespace(request=remote.request, close=lambda: None))
    monkeypatch.setattr(http, "_shared", {})
    return SimpleNamespace(root=root, remote=remote)


@pytest.fixture
def home_controller(qapp, tracker_home, event_bus):
    """A controller on the ``tracker_home`` data with the real tracker
    service, wired as the launcher does; shut down after the test."""
    from memanga.config import Config
    from memanga.state import State

    made = AppController(config=Config(config_dir=tracker_home.root),
                         state=State(config_dir=tracker_home.root), events=event_bus,
                         worker=FakeWorker(), network=FakeNetwork(), trackers=None,
                         toasts=FakeToasts())
    made.trackers = tracker_service.TrackerService(
        event_bus, lambda: made.config, lambda: made.state,
        network=lambda: made.network)
    yield made
    made.shutdown()


# ── ported from tests/unit/gui/test_app_trackers.py ─────────────────

def test_start_back_online_and_a_check_each_ask_for_one_drain(controller, event_bus,
                                                              monkeypatch):
    monkeypatch.setattr(tracker_service, "START_DELAY_MS", 200)
    controller.start()
    timer = controller._tracker_start_timer
    assert timer.isActive() and timer.isSingleShot() and timer.interval() == 200
    controller._drain_startup()
    asked = controller.trackers.drains
    event_bus.publish("check_complete", {"results": [], "request_id": 7})
    event_bus.publish("check_complete", {"results": [], "errors": ["offline"]})
    controller.pump.tick()
    assert asked == ["startup"]  # a correlated or failed check asks nothing
    event_bus.publish("check_complete", {"results": [], "errors": []})
    controller.pump.tick()
    event_bus.publish("network_online", {})
    controller.pump.tick()
    controller._drain_online()
    assert asked == ["startup", "check", "online"]


def test_closing_returns_within_the_grace_with_the_state_saved(tracker_home,
                                                               home_controller):
    remote = tracker_home.remote
    remote.gate.clear()
    home_controller.state.mark_chapter_read(TITLE, "6")
    assert home_controller.trackers.chapter_finished(TITLE, ["6"]) is True
    assert remote.started.wait(5)  # the request hangs
    start = time.monotonic()
    home_controller.shutdown()
    assert time.monotonic() - start < tracker_service.SHUTDOWN_GRACE + 1.5
    saved = json.loads((tracker_home.root / "state.json").read_text())
    entry = saved["manga"][TITLE]
    assert "6" in entry["read_chapters"]
    assert entry["tracker_sync"]["anilist"]["pending"]["state"] == "pending"
    remote.gate.set()
    assert remote.violations == []


def test_a_check_turns_read_elsewhere_progress_into_chapter_marks_once(
        tracker_home, home_controller, monkeypatch):
    drains = []
    monkeypatch.setattr(home_controller.trackers, "request_drain",
                        lambda reason: drains.append(reason) or True)
    entry = next(m for m in home_controller.config.get("manga") if m["title"] == OTHER)
    chapters = [SimpleNamespace(number=str(n), url=f"https://example.test/{n}")
                for n in range(1, 13)]
    data = {"results": [{"manga": entry, "chapters": [], "all_chapters": chapters}],
            "errors": [], "request_id": 1}
    home_controller.on_check_complete(data)
    state = home_controller.state
    assert state.get_external_chapters(OTHER) == [str(n) for n in range(1, 11)]
    assert state.get_downloaded_chapters(OTHER) == []
    assert state.trackers.get_pending(OTHER, "anilist", 30002) is None
    home_controller.on_check_complete(data)
    assert state.get_external_chapters(OTHER) == [str(n) for n in range(1, 11)]
    assert '"pending"' not in json.dumps(state.get("manga"))
    assert drains == []  # a correlated check asks for no tracker update
    assert tracker_home.remote.calls == []


# ── the retry timer, notices and accounts ───────────────────────────

NOW = 1_800_000_000.0


@pytest.fixture
def timed_controller(qapp, config, state, event_bus):
    made = AppController(config=config, state=state, events=event_bus,
                         worker=FakeWorker(), network=FakeNetwork(),
                         trackers=FakeTrackers(), toasts=FakeToasts(),
                         clock=lambda: NOW)
    yield made
    made.shutdown()


def test_finished_job_arms_the_retry_timer(timed_controller):
    payload = {"reason": "timer", "pairs": [], "next_due": NOW + 90}
    timed_controller.on_tracker_sync_finished(payload)
    timer = timed_controller._tracker_timer
    assert timer.isActive() and timer.isSingleShot()
    assert timer.interval() == int(tracker_service.timer_delay(payload, NOW) * 1000)
    timed_controller._drain_timer()
    assert timed_controller.trackers.drains == ["timer"]


def test_finished_job_without_due_stops_the_timer(timed_controller):
    timed_controller._tracker_timer.start(60_000)
    timed_controller.on_tracker_sync_finished({"reason": "timer", "pairs": []})
    assert timed_controller._tracker_timer.isActive() is False


def test_tracker_notices_are_recorded_and_toasted(controller, state, event_bus,
                                                  monkeypatch):
    seen_by = []

    def notices(payload, seen):
        seen_by.append(seen)
        return [("warn", "AniList needs you to sign in again."),
                ("system", "Tracker updates: 1 sent, 0 queued, 0 not sent.")], "Sign in"

    monkeypatch.setattr(tracker_service, "notices", notices)
    added = []
    event_bus.subscribe("notification_added", added.append)
    controller.on_tracker_sync_finished({"reason": "finish", "pairs": []})
    event_bus.poll()
    assert [(n["type"], n["message"]) for n in state.get_notifications()] == [
        ("system", "Tracker updates: 1 sent, 0 queued, 0 not sent."),
        ("warn", "AniList needs you to sign in again.")]
    assert added == [{}]
    assert controller.toasts.shown == [("Sign in", "warning")]
    assert seen_by == [controller._tracker_seen]


def test_account_change_forgets_the_sign_in_notice_and_drains_on_connect(controller):
    controller._tracker_seen.update({"signin:anilist", "signin:mal"})
    controller.on_tracker_accounts_changed({"change": "disconnected", "provider": "mal"})
    assert controller._tracker_seen == {"signin:anilist"}
    assert controller.trackers.drains == []
    controller.on_tracker_accounts_changed({"change": "connected", "provider": "anilist"})
    assert controller._tracker_seen == set()
    assert controller.trackers.drains == ["connect"]
    controller.on_tracker_accounts_changed({"change": "failed", "provider": "mal"})
    controller.on_tracker_accounts_changed("not a dict")
    assert controller.trackers.drains == ["connect"]


def test_drain_slots_do_nothing_while_closing(controller):
    controller.closing = True
    controller._drain_timer()
    controller._drain_startup()
    controller._drain_online()
    assert controller.trackers.drains == []


def test_a_failing_drain_never_leaves_the_slot(controller, monkeypatch, caplog):
    def broken(_reason):
        raise RuntimeError("tracker queue broke")

    monkeypatch.setattr(controller.trackers, "request_drain", broken)
    controller._drain_startup()
    assert any(r.exc_info for r in caplog.records)


def test_shutdown_stops_the_tracker_timers(controller, calls):
    controller.start()
    controller._tracker_timer.start(60_000)
    controller._tracker_online_timer.start(60_000)
    stopped = []
    real_shutdown = controller.trackers.shutdown

    def shutdown(*args, **kwargs):
        stopped.append([t.isActive() for t in (controller._tracker_timer,
                                                controller._tracker_start_timer,
                                                controller._tracker_online_timer)])
        real_shutdown(*args, **kwargs)

    controller.trackers.shutdown = shutdown
    controller.shutdown()
    assert stopped == [[False, False, False]]
