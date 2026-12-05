"""The app window's tracker triggers, close order and the "read elsewhere"
resolution after a check (the real window, offscreen).

Requests are faked at the requests boundary (provider requests must come
from the tracker thread) and tokens live in an in-memory keyring. Ids,
titles and tokens are invented.
"""

from __future__ import annotations

import io
import json
import threading
import time
import weakref
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
import requests
from requests.structures import CaseInsensitiveDict

from memanga.gui import tracker_service
from memanga.trackers.tokens import Tokens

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
    elsewhere), AniList connected, short trigger delays. Listed before
    ``app_window`` so the window reads it."""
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
def drains(monkeypatch):
    """Every drain asked for, kept per service from its construction on.
    Listed before ``app_window``: the start timer can fire as soon as setup
    ends, before the test body runs. Per service, because the start timer of
    a window an earlier test closed can still fire here. Services are held
    weakly."""
    asked = weakref.WeakKeyDictionary()
    monkeypatch.setattr(
        tracker_service.TrackerService, "request_drain",
        lambda self, reason: asked.setdefault(self, []).append(reason) or True)
    return asked


def test_start_back_online_and_a_check_each_ask_for_one_drain(tracker_home, drains,
                                                              app_window, qtbot):
    asked = drains.setdefault(app_window.trackers, [])
    qtbot.waitUntil(lambda: "startup" in asked, timeout=5000)
    app_window.events.publish("check_complete", {"results": [], "request_id": 7})
    app_window.events.publish("check_complete", {"results": [], "errors": ["offline"]})
    qtbot.wait(300)
    assert asked == ["startup"]  # a correlated or failed check asks nothing
    app_window.events.publish("check_complete", {"results": [], "errors": []})
    qtbot.waitUntil(lambda: "check" in asked, timeout=5000)
    app_window.events.publish("network_online", {})
    qtbot.waitUntil(lambda: "online" in asked, timeout=5000)
    qtbot.wait(300)
    assert sorted(asked) == ["check", "online", "startup"]


def test_drains_are_recorded_per_service(drains):
    make = tracker_service.TrackerService.__new__
    mine, other = (make(tracker_service.TrackerService) for _ in range(2))
    assert mine.request_drain("startup") is True  # before anyone reads the list
    other.request_drain("startup")                # another window's service
    asked = drains.setdefault(mine, [])
    assert asked == ["startup"]
    other.request_drain("check")
    mine.request_drain("check")
    assert asked == ["startup", "check"]
    gone = weakref.ref(other)
    del other
    assert gone() is None and list(drains) == [mine]


def test_closing_returns_within_the_grace_with_the_state_saved(tracker_home, app_window):
    remote = tracker_home.remote
    remote.gate.clear()
    app_window.app_state.mark_chapter_read(TITLE, "6")
    assert app_window.trackers.chapter_finished(TITLE, ["6"]) is True
    assert remote.started.wait(5)  # the request hangs
    start = time.monotonic()
    app_window.close()
    assert time.monotonic() - start < tracker_service.SHUTDOWN_GRACE + 1.5
    saved = json.loads((tracker_home.root / "state.json").read_text())
    entry = saved["manga"][TITLE]
    assert "6" in entry["read_chapters"]
    assert entry["tracker_sync"]["anilist"]["pending"]["state"] == "pending"
    remote.gate.set()
    assert remote.violations == []


def test_a_check_turns_read_elsewhere_progress_into_chapter_marks_once(
        tracker_home, app_window, qtbot):
    entry = next(m for m in app_window.config.get("manga") if m["title"] == OTHER)
    chapters = [SimpleNamespace(number=str(n), url=f"https://example.test/{n}")
                for n in range(1, 13)]
    data = {"results": [{"manga": entry, "chapters": [], "all_chapters": chapters}],
            "errors": [], "request_id": 1}
    app_window._on_check_complete(data)
    state = app_window.app_state
    assert state.get_external_chapters(OTHER) == [str(n) for n in range(1, 11)]
    assert state.get_downloaded_chapters(OTHER) == []
    assert state.trackers.get_pending(OTHER, "anilist", 30002) is None
    app_window._on_check_complete(data)
    assert state.get_external_chapters(OTHER) == [str(n) for n in range(1, 11)]
    assert '"pending"' not in json.dumps(state.get("manga"))
    qtbot.wait(200)
    assert tracker_home.remote.calls == []
